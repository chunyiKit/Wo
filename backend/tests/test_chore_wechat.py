"""家务一次性微信授权、事务队列和并发发送；不调用真实微信。"""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete
from sqlmodel import select

from app.core.config import settings
from app.core.database import async_session_maker
from app.models.family import Family
from app.models.membership import Membership
from app.models.user import User
from app.models.wechat_chore import WeChatChoreDelivery, WeChatChoreSubscription
from app.plugins.chore.models import Chore
from app.services import chore_wechat as service
from app.services.session import CLIENT_MP, issue_session
from app.services.wechat_subscribe_client import WeChatSendError

TEMPLATE = "synthetic-chore-template"


@pytest.fixture
async def case(client, authenticated_account_factory, monkeypatch):
    actor, actor_token = await authenticated_account_factory()
    uid, app_token = await authenticated_account_factory()
    monkeypatch.setattr(settings, "wechat_subscribe_enabled", True)
    monkeypatch.setattr(settings, "wechat_app_id", "synthetic-appid")
    monkeypatch.setattr(settings, "wechat_app_secret", "synthetic-secret")
    monkeypatch.setattr(settings, "wechat_chore_template_id", TEMPLATE)
    actor_headers = {"Authorization": "Bearer " + actor_token}
    fid = (
        await client.post("/api/v1/families", headers=actor_headers, json={"name": "家务微信测试"})
    ).json()["data"]["id"]
    async with async_session_maker() as session:
        user = await session.get(User, uid)
        user.wechat_openid = "synthetic-chore-" + uuid4().hex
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
    base = f"/api/v1/families/{fid}/plugins/chore"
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
    r = await case["client"].post(
        case["base"] + "/chores",
        headers=case["actor_headers"],
        json={"title": "洗碗", "assigned_to": str(case["uid"]), **overrides},
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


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
                    select(WeChatChoreSubscription).where(
                        WeChatChoreSubscription.user_id == case["uid"]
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


async def test_assignment_exact_template_once_old_receipt_cannot_rearm(case):
    await authorize(case)
    await create(case)
    messages = []

    async def sender(**message):
        messages.append(message)

    assert await drain(sender) == 1
    assert await drain(sender) == 0
    assert messages[0]["template_id"] == TEMPLATE
    assert messages[0]["data"] == {
        "thing2": {"value": "新家务：洗碗"},
        "thing18": {"value": "测试负责人"},
    }
    assert messages[0]["page"] == f"pages/index/index?plugin=chore&familyId={case['fid']}"
    assert (await authorize(case)).json()["data"]["status"] == "sent"
    await create(case)
    assert await drain(sender) == 0
    assert len(messages) == 1


async def test_manual_reminder_after_new_authorization_only_not_historical_events(case):
    chore = await create(case)
    await authorize(case)
    sent = []

    async def sender(**message):
        sent.append(message)

    assert await drain(sender) == 0
    r = await case["client"].post(
        case["base"] + f"/chores/{chore['id']}/remind", headers=case["actor_headers"]
    )
    assert r.status_code == 200
    assert await drain(sender) == 1
    assert sent[0]["data"]["thing2"]["value"] == "记得完成：洗碗"
    assert (await authorize(case, request_id=str(uuid4()))).json()["data"]["status"] == "armed"
    assert await drain(sender) == 0


async def test_self_assignment_and_unrelated_edits_do_not_consume_authorization(case):
    await authorize(case)
    r = await case["client"].post(
        case["base"] + "/chores",
        headers=case["headers"],
        json={"title": "自己安排", "assigned_to": str(case["uid"])},
    )
    chore = r.json()["data"]
    await case["client"].put(
        case["base"] + "/chores/" + chore["id"],
        headers=case["actor_headers"],
        json={"note": "仅编辑备注"},
    )

    async def sender(**message):
        pytest.fail("自己指派和普通编辑不应触发微信通知")

    assert await drain(sender) == 0
    assert (await status(case))["status"] == "armed"


@pytest.mark.parametrize(
    "reason",
    [
        "unbind",
        "leave",
        "muted",
        "done",
        "reassign",
        "delete",
        "changed_app",
        "changed_template",
        "cancel",
    ],
)
async def test_sender_rechecks_current_recipient_and_task(case, reason, monkeypatch):
    await authorize(case)
    chore = await create(case)
    async with async_session_maker() as session:
        user = await session.get(User, case["uid"])
        row = await session.get(Chore, UUID(chore["id"]))
        if reason == "unbind":
            user.wechat_openid = None
        elif reason == "muted":
            user.notification_prefs = {"sources": {"chore": False}}
        elif reason == "leave":
            await session.execute(
                delete(Membership).where(
                    Membership.user_id == case["uid"], Membership.family_id == case["fid"]
                )
            )
        elif reason == "done":
            row.done = True
        elif reason == "reassign":
            row.assigned_to = case["actor"]
        elif reason == "delete":
            await session.delete(row)
        session.add(user)
        if reason != "delete":
            session.add(row)
        await session.commit()
    if reason == "changed_app":
        monkeypatch.setattr(settings, "wechat_app_id", "different-app")
    if reason == "changed_template":
        monkeypatch.setattr(settings, "wechat_chore_template_id", "different-template")
    if reason == "cancel":
        r = await case["client"].delete(case["url"], headers=case["headers"])
        assert r.json()["data"]["cancelled"] == 1

    async def sender(**message):
        pytest.fail("已失效的家务通知不能发送")

    assert await drain(sender) == 0


async def test_concurrent_workers_and_multiple_jobs_consume_one_grant_once(case):
    await authorize(case)
    await create(case)
    await create(case, title="倒垃圾")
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
    await create(case)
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
    await create(case)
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
    await create(case)
    async with async_session_maker() as session:
        row = (
            await session.execute(
                select(WeChatChoreDelivery)
                .join(WeChatChoreSubscription)
                .where(WeChatChoreSubscription.user_id == case["uid"])
            )
        ).scalar_one()
        grant = await session.get(WeChatChoreSubscription, row.subscription_id)
        row.status, grant.status = "sending", "sending"
        row.claimed_at = datetime.now(UTC) - timedelta(minutes=11)
        session.add(row)
        session.add(grant)
        await session.commit()

    async def sender(**message):
        pytest.fail("发送结果不明时不能自动重试")

    assert await drain(sender) == 0
    assert (await status(case))["status"] == "uncertain"


async def test_queue_rolls_back_with_chore_transaction(case):
    await authorize(case)
    async with async_session_maker() as session:
        row = Chore(family_id=case["fid"], title="将回滚", assigned_to=case["uid"])
        session.add(row)
        await session.flush()
        assert await service.stage(session, row, "chore_reminder")
        await session.rollback()

    async def sender(**message):
        pytest.fail("业务回滚不能留下微信通知")

    assert await drain(sender) == 0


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
    await create(case)
    r = await case["client"].delete("/api/v1/me/wechat", headers=case["headers"])
    assert r.status_code == 200, r.text
    async with async_session_maker() as session:
        assert await session.get(WeChatChoreSubscription, case["payload"]["request_id"]) is None


async def test_cannot_reuse_another_users_receipt_or_send_across_families(case):
    await authorize(case)
    async with async_session_maker() as session:
        actor = await session.get(User, case["actor"])
        actor.wechat_openid = "synthetic-actor-" + uuid4().hex
        session.add(actor)
        token = await issue_session(session, actor.id, client=CLIENT_MP, ttl_days=1)
    r = await case["client"].post(
        case["url"], headers={"Authorization": "Bearer " + token}, json=case["payload"]
    )
    assert r.status_code == 409
    async with async_session_maker() as session:
        # 没有本家庭授权时，其他家庭的同一负责人也不能借用旧授权。
        other = Family(name="其他测试家庭")
        session.add(other)
        await session.flush()
        chore = Chore(family_id=other.id, title="其他家庭家务", assigned_to=case["uid"])
        session.add(chore)
        await session.flush()
        assert not await service.stage(session, chore, "chore_reminder")
        await session.rollback()


async def test_completed_task_keeps_unused_authorization_for_future_reminder(case):
    await authorize(case)
    chore = await create(case)
    base = case["base"] + "/chores/" + chore["id"]
    await case["client"].post(base + "/complete", headers=case["actor_headers"])
    calls = []

    async def sender(**message):
        calls.append(message)

    assert await drain(sender) == 0
    assert (await status(case))["status"] == "armed"
    await case["client"].post(base + "/reopen", headers=case["actor_headers"])
    await case["client"].post(base + "/remind", headers=case["actor_headers"])
    assert await drain(sender) == 1
    assert len(calls) == 1


def test_template_text_is_bounded_and_strips_control_whitespace():
    data = service.message_data(Chore(title="家务\n" * 20), "负责人\n" * 20, "chore_reminder")
    assert set(data) == {"thing2", "thing18"}
    for field in data.values():
        assert len(field["value"]) <= 20
        assert "\n" not in field["value"]
