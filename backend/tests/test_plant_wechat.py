"""植物养护一次性微信授权、事务队列和并发发送；不调用真实微信。"""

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
from app.models.plugin import InstalledPlugin
from app.models.user import User
from app.models.wechat_plant import WeChatPlantDelivery, WeChatPlantSubscription
from app.plugins.plant.models import Plant
from app.services import plant_wechat as service
from app.services.session import CLIENT_MP, issue_session
from app.services.wechat_subscribe_client import WeChatSendError

TEMPLATE = "synthetic-plant-template"


@pytest.fixture
async def case(client, authenticated_account_factory, monkeypatch):
    actor, actor_token = await authenticated_account_factory()
    uid, app_token = await authenticated_account_factory()
    monkeypatch.setattr(settings, "wechat_subscribe_enabled", True)
    monkeypatch.setattr(settings, "wechat_app_id", "synthetic-appid")
    monkeypatch.setattr(settings, "wechat_app_secret", "synthetic-secret")
    monkeypatch.setattr(settings, "wechat_plant_template_id", TEMPLATE)
    actor_headers = {"Authorization": "Bearer " + actor_token}
    fid = (
        await client.post(
            "/api/v1/families", headers=actor_headers, json={"name": "植物养护微信测试"}
        )
    ).json()["data"]["id"]
    async with async_session_maker() as session:
        user = await session.get(User, uid)
        user.wechat_openid = "synthetic-plant-" + uuid4().hex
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
    base = f"/api/v1/families/{fid}/plugins/plant"
    assert (
        await client.post(
            f"/api/v1/families/{fid}/plugins", headers=actor_headers, json={"plugin_id": "plant"}
        )
    ).status_code == 201
    data = {
        "client": client,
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
    due = overrides.pop("next_water_due", service.local_today().isoformat())
    r = await case["client"].post(
        case["base"] + "/plants",
        headers=case["actor_headers"],
        json={"name": "绿萝", "water_interval_days": 3, **overrides},
    )
    assert r.status_code == 201, r.text
    data = r.json()["data"]
    async with async_session_maker() as session:
        row = await session.get(Plant, UUID(data["id"]))
        if row.water_interval_days:
            row.next_water_due = date.fromisoformat(due)
        session.add(row)
        await session.commit()
    return (
        await case["client"].get(
            case["base"] + "/plants/" + data["id"], headers=case["actor_headers"]
        )
    ).json()["data"]


async def check(case):
    from app.plugins.plant.reminders import check_due_plants

    async with async_session_maker() as session:
        return await check_due_plants(session, family_id=UUID(case["fid"]))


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
                    select(WeChatPlantSubscription).where(
                        WeChatPlantSubscription.user_id == case["uid"]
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
    await trigger(case, name="车险")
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
                select(WeChatPlantDelivery)
                .join(WeChatPlantSubscription)
                .where(WeChatPlantSubscription.user_id == case["uid"])
            )
        ).scalar_one()
        grant = await session.get(WeChatPlantSubscription, row.subscription_id)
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
        assert await session.get(WeChatPlantSubscription, case["payload"]["request_id"]) is None


async def test_due_payload_once_and_old_receipt_never_rearms(case):
    await authorize(case)
    await trigger(case, name="植物\n" * 10)
    sent = []

    async def sender(**message):
        sent.append(message)

    assert await drain(sender) == 1
    assert await drain(sender) == 0
    assert len(sent) == 1
    assert sent[0]["template_id"] == TEMPLATE
    assert sent[0]["data"]["time3"]["value"] == service.local_today().isoformat() + " 00:00"
    assert sent[0]["data"]["thing2"]["value"] == "今天该浇水了，请留意植株状态"
    assert "\n" not in sent[0]["data"]["thing10"]["value"]
    assert len(sent[0]["data"]["thing10"]["value"]) <= 20
    assert sent[0]["page"] == f"pages/index/index?plugin=plant&familyId={case['fid']}"
    assert (await authorize(case)).json()["data"]["status"] == "sent"


async def test_overdue_uses_original_care_date_after_advancing(case):
    await authorize(case)
    due = service.local_today() - timedelta(days=2)
    await trigger(
        case,
        next_water_due=due.isoformat(),
    )
    sent = []

    async def sender(**message):
        sent.append(message)

    assert await drain(sender) == 1
    assert sent[0]["data"]["thing2"]["value"] == "浇水已逾期 2 天，请安排养护"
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
        "marker",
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
        row = await session.get(Plant, UUID(item["id"]))
        user = await session.get(User, case["uid"])
        if reason == "pause":
            row.water_interval_days = None
        if reason == "renew":
            row.next_water_due += timedelta(days=365)
        if reason == "disabled":
            ip = (
                await session.execute(
                    select(InstalledPlugin).where(
                        InstalledPlugin.family_id == case["fid"],
                        InstalledPlugin.plugin_id == "plant",
                    )
                )
            ).scalar_one()
            ip.enabled = False
            session.add(ip)
        if reason == "marker":
            row.last_notified_water_due = None
        if reason == "unbind":
            user.wechat_openid = None
        if reason == "muted":
            user.notification_prefs = {"sources": {"plant": False}}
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
        monkeypatch.setattr(settings, "wechat_plant_template_id", "other")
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
                    select(WeChatPlantDelivery)
                    .join(WeChatPlantSubscription)
                    .where(WeChatPlantSubscription.user_id == case["uid"])
                )
            )
            .scalars()
            .all()
        )
        assert len(deliveries) == 1


async def test_cancelled_item_keeps_grant_for_future_event(case):
    await authorize(case)
    item = await trigger(case)
    await case["client"].put(
        case["base"] + "/plants/" + item["id"],
        headers=case["actor_headers"],
        json={"water_interval_days": None},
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


async def test_fert_uses_original_date_and_does_not_borrow_expiry_grant(case):
    from app.models.wechat_expiry import WeChatExpirySubscription

    item = await create(case, water_interval_days=None, fert_interval_days=7)
    due = service.local_today() - timedelta(days=1)
    async with async_session_maker() as s:
        row = await s.get(Plant, UUID(item["id"]))
        row.next_fert_due = due
        s.add(row)
        s.add(
            WeChatExpirySubscription(
                id=uuid4(),
                user_id=case["uid"],
                family_id=case["fid"],
                app_id=settings.wechat_app_id,
                openid="synthetic",
                template_id=TEMPLATE,
            )
        )
        await s.commit()
    await check(case)

    async def no_sender(**message):
        pytest.fail("不能借用其他插件授权")

    assert await drain(no_sender) == 0
    await authorize(case)
    async with async_session_maker() as s:
        row = await s.get(Plant, UUID(item["id"]))
        row.next_fert_due = due
        s.add(row)
        await s.commit()
        # 新一期测试发生在授权后，重新设定去重标记。
        row.last_notified_fert_due = None
        s.add(row)
        await s.commit()
    await check(case)
    sent = []

    async def sender(**message):
        sent.append(message)

    assert await drain(sender) == 1
    assert sent[0]["data"]["time3"]["value"] == due.isoformat() + " 00:00"
    assert sent[0]["data"]["thing2"]["value"] == "施肥已逾期 1 天，请安排养护"
    assert sent[0]["data"]["thing10"]["value"].endswith("施肥")


async def test_ordinary_edit_keeps_both_dates_and_changed_cycle_only_rearms_itself(case):
    item = await create(case, fert_interval_days=9)
    url = case["base"] + "/plants/" + item["id"]
    r = await case["client"].put(
        url,
        headers=case["actor_headers"],
        json={"name": "绿萝新名称", "water_interval_days": 3, "fert_interval_days": 9},
    )
    assert r.status_code == 200
    assert r.json()["data"]["next_water_due"] == item["next_water_due"]
    assert r.json()["data"]["next_fert_due"] == item["next_fert_due"]
    r = await case["client"].put(
        url, headers=case["actor_headers"], json={"water_interval_days": 5}
    )
    assert r.json()["data"]["next_fert_due"] == item["next_fert_due"]
    assert (
        r.json()["data"]["next_water_due"]
        == (service.local_today() + timedelta(days=5)).isoformat()
    )


async def test_unrelated_fert_edit_does_not_cancel_water_message(case):
    await authorize(case)
    item = await trigger(case)
    await case["client"].put(
        case["base"] + "/plants/" + item["id"],
        headers=case["actor_headers"],
        json={"fert_interval_days": 7},
    )
    sent = []

    async def sender(**message):
        sent.append(message)

    assert await drain(sender) == 1


def test_advance_uses_injected_day_and_skips_missed_intervals():
    from app.plugins.plant.reminders import _advance

    assert _advance(date(2020, 1, 1), 3, today=date(2027, 1, 1)) > date(2027, 1, 1)
    assert _advance(date(2027, 1, 1), 3, today=date(2027, 1, 1)) == date(2027, 1, 4)
