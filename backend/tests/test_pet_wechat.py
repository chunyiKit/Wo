"""宠物照护一次性微信授权、事务队列和并发发送；不调用真实微信。"""

import asyncio
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete
from sqlmodel import select

from app.core.config import settings
from app.core.database import async_session_maker
from app.models.family import Family
from app.models.membership import Membership
from app.models.pet import Pet
from app.models.plugin import InstalledPlugin
from app.models.user import User
from app.models.wechat_pet import WeChatPetDelivery, WeChatPetSubscription
from app.plugins.pet.models import PetCarePlan
from app.services import pet_wechat as service
from app.services.session import CLIENT_MP, issue_session
from app.services.wechat_subscribe_client import WeChatSendError

TEMPLATE = "synthetic-pet-template"


@pytest.fixture
async def case(client, authenticated_account_factory, monkeypatch):
    actor, actor_token = await authenticated_account_factory()
    uid, app_token = await authenticated_account_factory()
    monkeypatch.setattr(settings, "wechat_subscribe_enabled", True)
    monkeypatch.setattr(settings, "wechat_app_id", "synthetic-appid")
    monkeypatch.setattr(settings, "wechat_app_secret", "synthetic-secret")
    monkeypatch.setattr(settings, "wechat_pet_template_id", TEMPLATE)
    actor_headers = {"Authorization": "Bearer " + actor_token}
    fid = (
        await client.post(
            "/api/v1/families", headers=actor_headers, json={"name": "宠物照护微信测试"}
        )
    ).json()["data"]["id"]
    async with async_session_maker() as session:
        user = await session.get(User, uid)
        user.wechat_openid = "synthetic-pet-" + uuid4().hex
        session.add(user)
        session.add(
            Membership(
                user_id=uid,
                family_id=fid,
                role="member",
                status="active",
                display_name="测试负责人",
                avatar_emoji="🐱",
            )
        )
        token = await issue_session(session, uid, client=CLIENT_MP, ttl_days=1)
    base = f"/api/v1/families/{fid}/plugins/pet"
    assert (
        await client.post(
            f"/api/v1/families/{fid}/plugins", headers=actor_headers, json={"plugin_id": "pet"}
        )
    ).status_code == 201
    pet = (
        await client.post(
            f"/api/v1/families/{fid}/pets",
            headers=actor_headers,
            json={"name": "团子", "emoji": "🐈"},
        )
    ).json()["data"]
    types = (await client.get(base + "/record-types", headers=actor_headers)).json()["data"]
    type_id = next(t["id"] for t in types if t["name"] == "驱虫")
    data = {
        "client": client,
        "pet": pet["id"],
        "type": type_id,
        "uid": uid,
        "actor": actor,
        "fid": fid,
        "base": base,
        "url": base + "/wechat-subscription",
        "headers": {"Authorization": "Bearer " + token},
        "actor_headers": actor_headers,
        "app_headers": {"Authorization": "Bearer " + app_token},
        "payload": {"request_id": str(uuid4()), "template_id": TEMPLATE},
    }
    try:
        yield data
    finally:
        async with async_session_maker() as session:
            await session.execute(delete(Family).where(Family.id == fid))
            await session.commit()


async def authorize(case, **overrides):
    return await case["client"].post(
        case["url"], headers=case["headers"], json={**case["payload"], **overrides}
    )


async def status(case):
    r = await case["client"].get(case["url"], headers=case["headers"])
    assert r.status_code == 200, r.text
    return r.json()["data"]


async def create(case, **overrides):
    r = await case["client"].post(
        case["base"] + "/pets/" + case["pet"] + "/plans",
        headers=case["actor_headers"],
        json={
            "record_type_id": case["type"],
            "name": "体内驱虫",
            "next_due_date": service.local_today().isoformat(),
            **overrides,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


async def check(case):
    from app.plugins.pet.reminders import check_due_pet_plans

    async with async_session_maker() as session:
        return await check_due_pet_plans(session, family_id=UUID(case["fid"]))


async def trigger(case, **overrides):
    item = await create(case, **overrides)
    await check(case)
    return item


async def drain(sender):
    async with async_session_maker() as session:
        return await service.dispatch_pending(session, sender)


async def test_registration_bound_mp_idempotent_and_private(case):
    assert (await status(case))["status"] == "none"
    for _ in range(2):
        r = await authorize(case)
        assert r.status_code == 200, r.text
        assert r.json()["data"]["status"] == "armed"
    assert (await authorize(case, request_id=str(uuid4()))).json()["data"]["status"] == "armed"
    async with async_session_maker() as session:
        rows = list(
            (
                await session.execute(
                    select(WeChatPetSubscription).where(
                        WeChatPetSubscription.user_id == case["uid"]
                    )
                )
            ).scalars()
        )
        assert len(rows) == 1
    assert "openid" not in str(await status(case))
    r = await case["client"].post(case["url"], headers=case["app_headers"], json=case["payload"])
    assert r.status_code == 403


async def test_registration_stale_template_and_unrelated_family_rejected(case):
    assert (await authorize(case, template_id="different")).status_code == 409
    r = await case["client"].post(
        case["url"].replace(case["fid"], str(uuid4())),
        headers=case["headers"],
        json=case["payload"],
    )
    assert r.status_code == 404
    assert (await status(case))["status"] == "none"


async def test_concurrent_workers_and_multiple_jobs_consume_one_grant_once(case):
    await authorize(case)
    await trigger(case)
    await trigger(case, name="清洁照护")
    calls = []

    async def sender(**message):
        calls.append(message)
        await asyncio.sleep(0.02)

    assert sum(await asyncio.gather(drain(sender), drain(sender))) == 1
    assert len(calls) == 1


@pytest.mark.parametrize(
    "code,uncertain,expected",
    [(43101, False, "needs_authorization"), (None, True, "uncertain"), (47003, False, "failed")],
)
async def test_terminal_results_are_not_resent(case, code, uncertain, expected):
    await authorize(case)
    await trigger(case)
    calls = []

    async def sender(**message):
        calls.append(message)
        raise WeChatSendError(code, uncertain=uncertain)

    assert await drain(sender) == 0
    assert await drain(sender) == 0
    assert len(calls) == 1
    assert (await status(case))["status"] == expected
    assert (await authorize(case)).json()["data"]["status"] == expected


async def test_explicit_rejection_bounded_retry(case):
    await authorize(case)
    await trigger(case)
    calls = []

    async def sender(**message):
        calls.append(message)
        raise WeChatSendError(-1)

    for _ in range(5):
        await drain(sender)
    assert len(calls) == 3
    assert (await status(case))["status"] == "failed"


async def test_abandoned_sending_becomes_uncertain(case):
    await authorize(case)
    await trigger(case)
    async with async_session_maker() as session:
        row = (
            await session.execute(
                select(WeChatPetDelivery)
                .join(WeChatPetSubscription)
                .where(WeChatPetSubscription.user_id == case["uid"])
            )
        ).scalar_one()
        grant = await session.get(WeChatPetSubscription, row.subscription_id)
        row.status, grant.status = "sending", "sending"
        row.claimed_at = datetime.now(UTC) - timedelta(minutes=11)
        session.add(row)
        session.add(grant)
        await session.commit()

    async def sender(**message):
        pytest.fail("发送结果不明时不能自动重试")

    assert await drain(sender) == 0
    assert (await status(case))["status"] == "uncertain"


async def test_disabled_and_muted_cannot_register(case, monkeypatch):
    monkeypatch.setattr(settings, "wechat_subscribe_enabled", False)
    assert not (await status(case))["available"]
    assert (await authorize(case)).status_code == 503
    monkeypatch.setattr(settings, "wechat_subscribe_enabled", True)
    async with async_session_maker() as session:
        user = await session.get(User, case["uid"])
        user.notification_prefs = {"push_enabled": False}
        session.add(user)
        await session.commit()
    assert not (await status(case))["available"]
    assert (await authorize(case)).status_code == 400


async def test_unbind_cleans_grants_and_queued_openid_snapshots(case):
    await authorize(case)
    await trigger(case)
    r = await case["client"].delete("/api/v1/me/wechat", headers=case["headers"])
    assert r.status_code == 200, r.text
    async with async_session_maker() as session:
        assert await session.get(WeChatPetSubscription, case["payload"]["request_id"]) is None


async def test_due_payload_once_and_old_receipt_never_rearms(case):
    await authorize(case)
    await trigger(case, name="照护\n" * 10)
    sent = []

    async def sender(**message):
        sent.append(message)

    assert await drain(sender) == 1
    assert await drain(sender) == 0
    assert len(sent) == 1
    assert sent[0]["template_id"] == TEMPLATE
    assert sent[0]["data"]["time3"]["value"] == service.local_today().isoformat() + " 00:00"
    assert sent[0]["data"]["thing2"]["value"] == "今天到期，请安排照护"
    assert "\n" not in sent[0]["data"]["thing10"]["value"]
    assert len(sent[0]["data"]["thing10"]["value"]) <= 20
    assert (
        sent[0]["page"]
        == f"pages/index/index?plugin=pet&familyId={case['fid']}&petId={case['pet']}"
    )
    assert (await authorize(case)).json()["data"]["status"] == "sent"


async def test_overdue_uses_actual_care_date(case):
    await authorize(case)
    due = service.local_today() - timedelta(days=2)
    await trigger(
        case,
        next_due_date=due.isoformat(),
    )
    sent = []

    async def sender(**message):
        sent.append(message)

    assert await drain(sender) == 1
    assert sent[0]["data"]["thing2"]["value"] == "已逾期 2 天，请安排照护"
    assert sent[0]["data"]["time3"]["value"] == due.isoformat() + " 00:00"


async def test_subscription_never_replays_old_events(case):
    await trigger(case)
    await authorize(case)
    sent = []

    async def sender(**message):
        sent.append(message)

    assert await check(case) == 0
    assert await drain(sender) == 0
    await trigger(case, name="新发生的到期提醒")
    assert await drain(sender) == 1


@pytest.mark.parametrize(
    "reason",
    [
        "pause",
        "renew",
        "disabled",
        "future",
        "archive",
        "complete",
        "unbind",
        "leave",
        "muted",
        "delete",
        "app",
        "template",
        "cancel",
    ],
)
async def test_sender_rechecks_identity_date_and_current_state(case, reason, monkeypatch):
    await authorize(case)
    item = await trigger(case)
    async with async_session_maker() as session:
        row = await session.get(PetCarePlan, UUID(item["id"]))
        user = await session.get(User, case["uid"])
        if reason == "pause":
            row.active = False
        if reason == "renew":
            row.next_due_date += timedelta(days=365)
        if reason == "disabled":
            ip = (
                await session.execute(
                    select(InstalledPlugin).where(
                        InstalledPlugin.family_id == case["fid"], InstalledPlugin.plugin_id == "pet"
                    )
                )
            ).scalar_one()
            ip.enabled = False
            session.add(ip)
        if reason == "future":
            row.next_due_date += timedelta(days=1)
        if reason == "complete":
            row.active = False
            row.next_due_date = None
        if reason == "archive":
            pet = await session.get(Pet, UUID(case["pet"]))
            pet.archived_at = datetime.now(UTC)
            session.add(pet)
        if reason == "unbind":
            user.wechat_openid = None
        if reason == "muted":
            user.notification_prefs = {"sources": {"pet": False}}
        if reason == "leave":
            await session.execute(
                delete(Membership).where(
                    Membership.user_id == case["uid"], Membership.family_id == case["fid"]
                )
            )
        if reason == "delete":
            await session.delete(row)
        else:
            session.add(row)
        session.add(user)
        await session.commit()
    if reason == "app":
        monkeypatch.setattr(settings, "wechat_app_id", "other")
    if reason == "template":
        monkeypatch.setattr(settings, "wechat_pet_template_id", "other")
    if reason == "cancel":
        await case["client"].delete(case["url"], headers=case["headers"])

    async def sender(**message):
        pytest.fail("失效提醒不能发送")

    assert await drain(sender) == 0


async def test_concurrent_due_scans_only_stage_once(case):
    await authorize(case)
    await create(case)
    assert sum(await asyncio.gather(check(case), check(case))) == 1
    async with async_session_maker() as session:
        deliveries = (
            (
                await session.execute(
                    select(WeChatPetDelivery)
                    .join(WeChatPetSubscription)
                    .where(WeChatPetSubscription.user_id == case["uid"])
                )
            )
            .scalars()
            .all()
        )
        assert len(deliveries) == 1


async def test_unchanged_date_edit_keeps_dedup_and_renewed_date_rearms(case):
    item = await trigger(case)
    body = {"name": "新名称", "next_due_date": item["next_due_date"], "note": "只改备注"}
    url = case["base"] + "/pets/" + case["pet"] + "/plans/" + item["id"]
    assert (
        await case["client"].patch(url, headers=case["actor_headers"], json=body)
    ).status_code == 200
    assert await check(case) == 0
    body["next_due_date"] = (service.local_today() - timedelta(days=1)).isoformat()
    await case["client"].patch(url, headers=case["actor_headers"], json=body)
    assert await check(case) == 1


async def test_cancelled_item_keeps_grant_for_future_event(case):
    await authorize(case)
    item = await trigger(case)
    await case["client"].patch(
        case["base"] + "/pets/" + case["pet"] + "/plans/" + item["id"],
        headers=case["actor_headers"],
        json={"active": False},
    )
    sent = []

    async def sender(**message):
        sent.append(message)

    assert await drain(sender) == 0
    assert (await status(case))["status"] == "armed"
    await trigger(case, name="下一项")
    assert await drain(sender) == 1


async def test_receipt_cannot_be_used_by_another_member(case):
    await authorize(case)
    async with async_session_maker() as session:
        user = await session.get(User, case["actor"])
        user.wechat_openid = "synthetic-" + uuid4().hex
        session.add(user)
        token = await issue_session(session, user.id, client=CLIENT_MP, ttl_days=1)
    r = await case["client"].post(
        case["url"], headers={"Authorization": "Bearer " + token}, json=case["payload"]
    )
    assert r.status_code == 409


async def test_new_subscription_does_not_borrow_expiry_grant(case):
    from app.models.wechat_expiry import WeChatExpirySubscription

    async with async_session_maker() as session:
        session.add(
            WeChatExpirySubscription(
                id=uuid4(),
                user_id=case["uid"],
                family_id=case["fid"],
                app_id=settings.wechat_app_id,
                openid="synthetic",
                template_id=TEMPLATE,
            )
        )
        await session.commit()
    await trigger(case)

    async def sender(**message):
        pytest.fail("不能借用其他插件额度")

    assert await drain(sender) == 0


async def test_rollback_and_other_family_do_not_stage(case):
    await authorize(case)
    item = await create(case)
    async with async_session_maker() as session:
        row = await session.get(PetCarePlan, UUID(item["id"]))
        assert await service.stage(session, row, "pet_care_due", recipient_id=case["uid"])
        await session.rollback()

    async def sender(**message):
        pytest.fail("回滚不能留下队列")

    assert await drain(sender) == 0
    async with async_session_maker() as session:
        row = await session.get(PetCarePlan, UUID(item["id"]))
        other = Family(name="其他验收家庭")
        session.add(other)
        await session.flush()
        row.family_id = other.id
        assert not await service.stage(session, row, "pet_care_due", recipient_id=case["uid"])
        await session.rollback()


def test_read_and_preview_use_beijing_day(monkeypatch):
    from app.plugins.pet import service as pet_service
    from app.plugins.pet.models import PetRecordType

    monkeypatch.setattr(pet_service, "local_today", lambda: date(2027, 1, 1))
    t = PetRecordType(family_id=uuid4(), name="驱虫")
    row = PetCarePlan(
        family_id=t.family_id,
        pet_id=uuid4(),
        record_type_id=t.id,
        name="驱虫",
        next_due_date=date(2027, 1, 2),
    )
    assert pet_service.plan_read(row, t).days_until == 1


async def test_completed_once_plan_can_safely_replay_same_receipt(case):
    item = await create(case)
    url = case["base"] + "/pets/" + case["pet"] + "/plans/" + item["id"] + "/completions"
    payload = {"scheduled_due_date": item["next_due_date"]}
    a = await case["client"].post(url, headers=case["actor_headers"], json=payload)
    b = await case["client"].post(url, headers=case["actor_headers"], json=payload)
    assert a.status_code == b.status_code == 201
    assert a.json()["data"]["id"] == b.json()["data"]["id"]


async def test_changed_schedule_cannot_complete_old_nonexistent_occurrence(case):
    item = await create(case, recurrence_unit="month")
    url = case["base"] + "/pets/" + case["pet"] + "/plans/" + item["id"] + "/completions"
    stale = (service.local_today() - timedelta(days=1)).isoformat()
    r = await case["client"].post(
        url, headers=case["actor_headers"], json={"scheduled_due_date": stale}
    )
    assert r.status_code == 409


async def test_record_read_is_family_and_pet_scoped_and_includes_creator(case):
    url = case["base"] + "/pets/" + case["pet"] + "/records"
    made = await case["client"].post(
        url,
        headers=case["actor_headers"],
        json={
            "record_type_id": case["type"],
            "name": "健康记录验收",
            "occurred_on": service.local_today().isoformat(),
        },
    )
    assert made.status_code == 201
    target = url + "/" + made.json()["data"]["id"]
    found = await case["client"].get(target, headers=case["headers"])
    assert found.status_code == 200
    assert found.json()["data"]["creator_name"]
    wrong = await case["client"].get(
        target.replace(case["pet"], str(uuid4())), headers=case["headers"]
    )
    assert wrong.status_code == 404
    await case["client"].delete(target, headers=case["actor_headers"])
    assert (await case["client"].get(target, headers=case["headers"])).status_code == 404


async def test_existing_plan_with_archived_type_can_be_paused(case):
    item = await create(case)
    r = await case["client"].patch(
        case["base"] + "/record-types/" + case["type"],
        headers=case["actor_headers"],
        json={"archived": True},
    )
    assert r.status_code == 200
    r = await case["client"].patch(
        case["base"] + "/pets/" + case["pet"] + "/plans/" + item["id"],
        headers=case["actor_headers"],
        json={"active": False},
    )
    assert r.status_code == 200
    assert not r.json()["data"]["active"]


async def test_concurrent_plan_completion_creates_one_record(case):
    item = await create(case, recurrence_unit="month")
    url = case["base"] + "/pets/" + case["pet"] + "/plans/" + item["id"] + "/completions"

    async def complete():
        return await case["client"].post(
            url, headers=case["actor_headers"], json={"scheduled_due_date": item["next_due_date"]}
        )

    a, b = await asyncio.gather(complete(), complete())
    assert a.status_code == b.status_code == 201
    assert a.json()["data"]["id"] == b.json()["data"]["id"]
