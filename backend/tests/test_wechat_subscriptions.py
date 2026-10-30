"""一次性授权的登记、隔离和持久发送状态；不访问真实微信。"""

import asyncio
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import delete
from sqlmodel import select

from app.core.config import settings
from app.core.database import async_session_maker
from app.models.family import Family
from app.models.membership import Membership
from app.models.user import User
from app.models.wechat_subscription import WeChatSubscription
from app.services import anniversary_wechat as service
from app.services.session import CLIENT_MP, issue_session
from app.services.wechat_subscribe_client import WeChatSendError, WeChatSubscribeClient

TODAY = date(2026, 5, 1)
TEMPLATE = "synthetic-anniversary-template"


@pytest.fixture
async def case(client, authenticated_account_factory, monkeypatch):
    uid, app_token = await authenticated_account_factory()
    monkeypatch.setattr(settings, "wechat_subscribe_enabled", True)
    monkeypatch.setattr(settings, "wechat_app_id", "synthetic-appid")
    monkeypatch.setattr(settings, "wechat_app_secret", "synthetic-secret")
    monkeypatch.setattr(settings, "wechat_anniversary_template_id", TEMPLATE)
    monkeypatch.setattr(service, "local_today", lambda: TODAY)
    async with async_session_maker() as session:
        user = await session.get(User, uid)
        user.wechat_openid = "test-openid-" + uuid4().hex
        session.add(user)
        token = await issue_session(session, uid, client=CLIENT_MP, ttl_days=1)
    headers = {"Authorization": "Bearer " + token}
    fid = (
        await client.post("/api/v1/families", headers=headers, json={"name": "微信提醒测试"})
    ).json()["data"]["id"]
    base = f"/api/v1/families/{fid}/plugins/anniversary"
    event = (
        await client.post(
            base + "/dates",
            headers=headers,
            json={
                "name": "结婚纪念日",
                "event_date": "2020-05-08",
                "notify_enabled": True,
                "notify_days_before": 7,
            },
        )
    ).json()["data"]
    payload = {"request_id": str(uuid4()), "template_id": TEMPLATE, "occurrence_date": "2026-05-08"}
    data = {
        "client": client,
        "uid": uid,
        "fid": fid,
        "base": base,
        "event": event,
        "url": base + "/dates/" + event["id"] + "/wechat-subscription",
        "headers": headers,
        "payload": payload,
        "app_token": app_token,
    }
    try:
        yield data
    finally:
        async with async_session_maker() as session:
            await session.execute(delete(Family).where(Family.id == fid))
            await session.commit()


async def status(case):
    response = await case["client"].get(
        case["base"] + "/wechat-subscriptions", headers=case["headers"]
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def authorize(case, **overrides):
    payload = {**case["payload"], **overrides}
    response = await case["client"].post(case["url"], headers=case["headers"], json=payload)
    return response


async def drain(sender, **kwargs):
    async with async_session_maker() as session:
        return await service.dispatch_due(session, sender, today=kwargs.get("today", TODAY))


async def test_register_idempotent_and_never_exposes_openid(case):
    before = await status(case)
    assert before["available"] and before["template_id"] == TEMPLATE
    assert before["subscriptions"][0]["status"] == "none"
    for _ in range(2):
        response = await authorize(case)
        assert response.status_code == 200, response.text
        assert response.json()["data"]["status"] == "armed"
    async with async_session_maker() as session:
        rows = (
            (
                await session.execute(
                    select(WeChatSubscription).where(
                        WeChatSubscription.user_id == case["uid"],
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(rows) == 1
    after = await status(case)
    assert after["subscriptions"][0]["occurrence_date"] == "2026-05-08"
    assert "openid" not in str(after) and "secret" not in str(after)


@pytest.mark.parametrize(
    "override",
    [
        {"template_id": "different"},
        {"occurrence_date": "2026-05-09"},
    ],
)
async def test_stale_template_or_date_is_rejected(case, override):
    response = await authorize(case, **override)
    assert response.status_code == 409
    assert (await status(case))["subscriptions"][0]["status"] == "none"


async def test_requires_bound_mp_session_and_membership(case):
    client = case["client"]
    response = await client.post(
        case["url"],
        json=case["payload"],
        headers={
            "Authorization": "Bearer " + case["app_token"],
        },
    )
    assert response.status_code == 403
    missing = case["url"].replace(case["fid"], str(uuid4()))
    assert (
        await client.post(missing, headers=case["headers"], json=case["payload"])
    ).status_code == 404
    async with async_session_maker() as session:
        user = await session.get(User, case["uid"])
        user.wechat_openid = None
        session.add(user)
        await session.commit()
    assert (await authorize(case)).status_code == 403


async def test_disabled_server_or_user_preferences_block_subscriptions(case, monkeypatch):
    monkeypatch.setattr(settings, "wechat_subscribe_enabled", False)
    assert not (await status(case))["available"]
    assert (await authorize(case)).status_code == 503
    monkeypatch.setattr(settings, "wechat_subscribe_enabled", True)
    async with async_session_maker() as session:
        user = await session.get(User, case["uid"])
        user.notification_prefs = {"sources": {"anniversary": False}}
        session.add(user)
        await session.commit()
    assert not (await status(case))["available"]
    assert (await authorize(case)).status_code == 400


async def test_due_sends_exact_template_once_and_consumed_receipt_cannot_rearm(case):
    assert (await authorize(case)).status_code == 200
    sent = []

    async def sender(**message):
        sent.append(message)

    assert await drain(sender, today=TODAY - timedelta(days=1)) == 0
    assert await drain(sender) == 1
    assert await drain(sender) == 0
    assert len(sent) == 1
    assert sent[0]["template_id"] == TEMPLATE
    assert sent[0]["data"] == {
        "date5": {"value": "2026-05-08"},
        "thing7": {"value": "结婚纪念日还有7天"},
    }
    assert sent[0]["page"] == f"pages/index/index?plugin=anniversary&familyId={case['fid']}"
    assert (await authorize(case)).json()["data"]["status"] == "sent"
    assert (await authorize(case, request_id=str(uuid4()))).json()["data"]["status"] == "sent"
    assert await drain(sender) == 0


@pytest.mark.parametrize(
    "reason",
    [
        "unbind",
        "leave",
        "muted",
        "disabled_event",
        "changed_date",
        "changed_app",
        "changed_template",
    ],
)
async def test_delivery_rechecks_recipient_and_event(case, reason, monkeypatch):
    await authorize(case)
    async with async_session_maker() as session:
        user = await session.get(User, case["uid"])
        if reason == "unbind":
            user.wechat_openid = None
        elif reason == "muted":
            user.notification_prefs = {"push_enabled": False}
        elif reason == "leave":
            await session.execute(
                delete(Membership).where(
                    Membership.user_id == case["uid"],
                    Membership.family_id == case["fid"],
                )
            )
        elif reason in ("disabled_event", "changed_date"):
            from app.plugins.anniversary.models import Anniversary

            event = await session.get(Anniversary, case["event"]["id"])
            if reason == "disabled_event":
                event.notify_enabled = False
            else:
                event.event_date = date(2020, 5, 9)
            session.add(event)
        session.add(user)
        await session.commit()
    if reason == "changed_app":
        monkeypatch.setattr(settings, "wechat_app_id", "different-app")
    if reason == "changed_template":
        monkeypatch.setattr(settings, "wechat_anniversary_template_id", "different-template")

    async def sender(**message):
        pytest.fail("不应发送已失效的微信提醒")

    assert await drain(sender) == 0


async def test_cancel_only_current_user_and_duplicate_old_receipt_cannot_restore(case):
    await authorize(case)
    result = await case["client"].delete(case["url"], headers=case["headers"])
    assert result.json()["data"]["cancelled"] == 1
    assert (await authorize(case)).json()["data"]["status"] == "cancelled"
    assert (await authorize(case, request_id=str(uuid4()))).json()["data"]["status"] == "armed"


@pytest.mark.parametrize(
    "code,uncertain,expected",
    [(43101, False, "needs_authorization"), (None, True, "uncertain"), (47003, False, "failed")],
)
async def test_terminal_send_results_do_not_blindly_retry(case, code, uncertain, expected):
    await authorize(case)
    calls = []

    async def sender(**message):
        calls.append(message)
        raise WeChatSendError(code, uncertain=uncertain)

    assert await drain(sender) == 0
    assert await drain(sender) == 0
    assert len(calls) == 1
    assert (await status(case))["subscriptions"][0]["status"] == expected
    # 重试同一个登记请求不能使已失败的授权重新激活。
    assert (await authorize(case)).json()["data"]["status"] == expected


async def test_explicit_rejection_retries_but_is_bounded(case):
    await authorize(case)
    calls = []

    async def sender(**message):
        calls.append(message)
        raise WeChatSendError(-1)

    for _ in range(5):
        await drain(sender)
    assert len(calls) == 3
    assert (await status(case))["subscriptions"][0]["status"] == "failed"


async def test_abandoned_sending_is_uncertain_not_resent(case):
    await authorize(case)
    async with async_session_maker() as session:
        row = await session.get(WeChatSubscription, case["payload"]["request_id"])
        row.status, row.claimed_at = "sending", datetime.now(UTC) - timedelta(minutes=11)
        session.add(row)
        await session.commit()

    async def sender(**message):
        pytest.fail("重启后不能重发上游结果不明的消息")

    await drain(sender)
    assert (await status(case))["subscriptions"][0]["status"] == "uncertain"


async def test_two_workers_deliver_once(case):
    await authorize(case)
    calls = []

    async def sender(**message):
        calls.append(message)
        await asyncio.sleep(0.02)

    assert sum(await asyncio.gather(drain(sender), drain(sender))) == 1
    assert len(calls) == 1


async def test_members_subscribe_and_cancel_independently(case, authenticated_account_factory):
    uid, _ = await authenticated_account_factory()
    async with async_session_maker() as session:
        user = await session.get(User, uid)
        user.wechat_openid = "test-member-" + uuid4().hex
        session.add(user)
        session.add(
            Membership(
                user_id=uid,
                family_id=case["fid"],
                role="member",
                status="active",
                display_name="测试成员",
            )
        )
        token = await issue_session(session, uid, client=CLIENT_MP, ttl_days=1)
    headers = {"Authorization": "Bearer " + token}
    await authorize(case)
    # 他人的 request_id 不能挪用到自己名下。
    response = await case["client"].post(case["url"], headers=headers, json=case["payload"])
    assert response.status_code == 409
    response = await case["client"].post(
        case["url"], headers=headers, json={**case["payload"], "request_id": str(uuid4())}
    )
    assert response.status_code == 200
    await case["client"].delete(case["url"], headers=case["headers"])
    sent = []

    async def sender(**message):
        sent.append(message)

    assert await drain(sender) == 1
    assert sent[0]["openid"] == user.wechat_openid


async def test_unbind_deletes_authorization_snapshots(case):
    await authorize(case)
    response = await case["client"].delete("/api/v1/me/wechat", headers=case["headers"])
    assert response.status_code == 200, response.text
    async with async_session_maker() as session:
        assert await session.get(WeChatSubscription, case["payload"]["request_id"]) is None


def test_template_content_is_bounded_and_contains_no_control_characters():
    from app.plugins.anniversary.models import Anniversary

    event = Anniversary(name="测试\n" * 20, event_date=TODAY)
    data = service.message_data(event, TODAY, TODAY)
    assert len(data["thing7"]["value"]) <= 20
    assert "\n" not in data["thing7"]["value"]
    assert data["date5"]["value"] == TODAY.isoformat()


def test_february_29_can_recur_in_non_leap_year():
    from app.plugins.anniversary.service import next_occurrence

    target = date(2024, 2, 29)
    assert next_occurrence(target, date(2026, 2, 1)) == date(2026, 2, 28)
    assert next_occurrence(target, date(2027, 3, 1)) == date(2028, 2, 29)


async def test_provider_refreshes_invalid_token_once_after_explicit_rejection():
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path.endswith("stable_token"):
            return httpx.Response(200, json={"access_token": "token", "expires_in": 7200})
        return httpx.Response(200, json={"errcode": 40014 if len(calls) == 2 else 0})

    client = WeChatSubscribeClient("app", "secret", transport=httpx.MockTransport(handler))
    await client.send(
        openid="synthetic-user", template_id=TEMPLATE, page="pages/index/index", data={}
    )
    assert len(calls) == 4


async def test_provider_stable_token_cache_and_exact_payload():
    calls = []

    def handler(request):
        import json

        body = json.loads(request.content)
        calls.append((request.url.path, body))
        if request.url.path.endswith("stable_token"):
            assert body["force_refresh"] is False
            return httpx.Response(200, json={"access_token": "synthetic-token", "expires_in": 7200})
        assert request.url.params["access_token"] == "synthetic-token"
        assert body["miniprogram_state"] == "trial"
        return httpx.Response(200, json={"errcode": 0})

    client = WeChatSubscribeClient(
        "app", "secret", state="trial", transport=httpx.MockTransport(handler)
    )
    for _ in range(2):
        await client.send(
            openid="synthetic-user", template_id=TEMPLATE, page="pages/index/index", data={}
        )
    assert len(calls) == 3


@pytest.mark.parametrize("mode", ["timeout", "invalid_json", "empty_payload"])
async def test_provider_unknown_result_is_not_retried(mode):
    calls = []

    def handler(request):
        if request.url.path.endswith("stable_token"):
            return httpx.Response(200, json={"access_token": "token", "expires_in": 7200})
        calls.append(request)
        if mode == "timeout":
            raise httpx.ReadTimeout("synthetic timeout")
        return (
            httpx.Response(200, text="not-json")
            if mode == "invalid_json"
            else httpx.Response(200, json={})
        )

    client = WeChatSubscribeClient("app", "secret", transport=httpx.MockTransport(handler))
    with pytest.raises(WeChatSendError) as raised:
        await client.send(
            openid="synthetic-user", template_id=TEMPLATE, page="pages/index/index", data={}
        )
    assert raised.value.uncertain
    assert len(calls) == 1
