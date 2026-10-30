"""一次授权仅服务于本人、一个家庭纪念日和一次周年。

与 App 的家庭通知分别发送：不会用一个人的授权通知全家，也不会把同一模板
的授权挪给别的插件。发送前持久化 sending；崩溃或网络结果不明后不自动重发。
"""

import asyncio
import contextlib
import logging
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.core.config import settings
from app.core.database import async_session_maker
from app.models.membership import Membership
from app.models.user import User
from app.models.wechat_subscription import WeChatSubscription
from app.plugins.anniversary.models import Anniversary
from app.plugins.anniversary.service import local_today, next_occurrence
from app.services.notification_prefs import notification_allowed
from app.services.wechat_subscribe_client import WeChatSendError, WeChatSubscribeClient

logger = logging.getLogger(__name__)
ACTIVE = ("armed", "sending")
MAX_ATTEMPTS = 3


def configured() -> bool:
    return bool(
        settings.wechat_subscribe_enabled
        and settings.wechat_app_id
        and settings.wechat_app_secret
        and settings.wechat_anniversary_template_id
    )


def current_status(row: WeChatSubscription | None, user: User) -> str:
    if (
        row is None
        or row.openid != user.wechat_openid
        or row.app_id != settings.wechat_app_id
        or row.template_id != settings.wechat_anniversary_template_id
    ):
        return "none"
    return row.status


def message_data(event: Anniversary, occurrence: date, today: date) -> dict:
    delta = (occurrence - today).days
    suffix = "就是今天" if delta <= 0 else f"还有{delta}天"
    name = " ".join(event.name.split())
    # 模板 1675：date5 是本次周年对应的公历日期，thing7 上限 20 字符。
    remark = name[: 20 - len(suffix)] + suffix
    return {"date5": {"value": occurrence.isoformat()}, "thing7": {"value": remark}}


async def latest_for(
    session: AsyncSession, user_id: UUID, event_id: UUID, occurrence: date
) -> WeChatSubscription | None:
    return (
        await session.execute(
            select(WeChatSubscription)
            .where(
                WeChatSubscription.user_id == user_id,
                WeChatSubscription.anniversary_id == event_id,
                WeChatSubscription.occurrence_date == occurrence,
            )
            .order_by(WeChatSubscription.created_at.desc(), WeChatSubscription.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def _lock_context(session: AsyncSession, candidate: WeChatSubscription):
    # 与解绑、注销和通知偏好修改一样先锁 user，再锁家庭成员和业务资源。
    user = (
        await session.execute(
            select(User)
            .where(User.id == candidate.user_id)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    member = (
        await session.execute(
            select(Membership)
            .where(
                Membership.user_id == candidate.user_id,
                Membership.family_id == candidate.family_id,
                Membership.status == "active",
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    event = (
        await session.execute(
            select(Anniversary)
            .where(
                Anniversary.id == candidate.anniversary_id,
                Anniversary.family_id == candidate.family_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    row = (
        await session.execute(
            select(WeChatSubscription)
            .where(
                WeChatSubscription.id == candidate.id,
            )
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    return user, member, event, row


def _valid(user, member, event, row, today: date) -> bool:
    return bool(
        user
        and user.deleted_at is None
        and user.password_hash
        and member
        and event
        and event.notify_enabled
        and row
        and user.wechat_openid
        and current_status(row, user) != "none"
        and notification_allowed(user.notification_prefs, "anniversary_due")
        and row.occurrence_date >= today
        and next_occurrence(event.event_date, today, is_lunar=event.is_lunar) == row.occurrence_date
    )


async def dispatch_due(session: AsyncSession, sender, *, today: date | None = None) -> int:
    if not configured():
        return 0
    today = today or local_today()
    now = datetime.now(UTC)
    # 丢失 worker 的发送无法判断上游是否收到；不重新排队，避免重复消耗授权。
    abandoned = list(
        (
            await session.execute(
                select(WeChatSubscription)
                .where(
                    WeChatSubscription.status == "sending",
                    WeChatSubscription.claimed_at < now - timedelta(minutes=10),
                )
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )
    for row in abandoned:
        row.status = "uncertain"
        session.add(row)
    await session.commit()
    # 在 SQL 中筛出真正到提醒日的记录，未到期的授权不占据批次、阻塞后面的发送。
    candidates = list(
        (
            await session.execute(
                select(WeChatSubscription)
                .join(
                    Anniversary,
                    Anniversary.id == WeChatSubscription.anniversary_id,
                )
                .where(
                    WeChatSubscription.status == "armed",
                    WeChatSubscription.occurrence_date.op("-")(Anniversary.notify_days_before)
                    <= today,
                )
                .order_by(WeChatSubscription.occurrence_date, WeChatSubscription.created_at)
                .limit(100)
            )
        )
        .scalars()
        .all()
    )
    count = 0
    for candidate in candidates:
        user, member, event, row = await _lock_context(session, candidate)
        if row is None or row.status != "armed":
            await session.commit()
            continue
        latest = await latest_for(session, row.user_id, row.anniversary_id, row.occurrence_date)
        if latest is None or latest.id != row.id:
            row.status = "cancelled"
            session.add(row)
            await session.commit()
            continue
        if not _valid(user, member, event, row, today):
            row.status = "expired" if row.occurrence_date < today else "cancelled"
            session.add(row)
            await session.commit()
            continue
        if (row.occurrence_date - today).days > event.notify_days_before:
            await session.commit()
            continue
        row.status, row.claimed_at = "sending", now
        row.attempts += 1
        session.add(row)
        await session.commit()
        # claim 已持久化；发送期间继续串行化解绑、取消及业务字段修改。
        user, member, event, row = await _lock_context(session, candidate)
        if row is None or row.status != "sending":
            await session.commit()
            continue
        latest = await latest_for(session, row.user_id, row.anniversary_id, row.occurrence_date)
        if not _valid(user, member, event, row, today) or latest is None or latest.id != row.id:
            row.status = "cancelled"
        elif (row.occurrence_date - today).days > event.notify_days_before:
            # claim 之后家人可能修改提前天数；未发出请求前可以安全重新排期。
            row.status = "armed"
            row.attempts -= 1
        else:
            try:
                await sender(
                    openid=row.openid,
                    template_id=row.template_id,
                    page=f"pages/index/index?plugin=anniversary&familyId={row.family_id}",
                    data=message_data(event, row.occurrence_date, today),
                )
            except WeChatSendError as exc:
                row.error_code = exc.code
                if exc.uncertain:
                    row.status = "uncertain"
                elif exc.code == 43101:
                    row.status = "needs_authorization"
                elif exc.code in (None, -1, 43108, 45009, 45011) and row.attempts < MAX_ATTEMPTS:
                    row.status = "armed"
                else:
                    row.status = "failed"
                logger.warning(
                    "wechat reminder %s: status=%s code=%s", row.id, row.status, exc.code
                )
            except Exception:
                # 自定义 sender 的异常也不能推断发送未发生。
                row.status = "uncertain"
                logger.warning("wechat reminder %s: unknown send result", row.id)
            else:
                row.status, row.sent_at, row.error_code = "sent", datetime.now(UTC), None
                count += 1
        session.add(row)
        await session.commit()
    return count


async def run_wechat_subscribe_loop(stop: asyncio.Event) -> None:
    sender = WeChatSubscribeClient(
        settings.wechat_app_id,
        settings.wechat_app_secret,
        timeout=settings.wechat_timeout_seconds,
        state=settings.wechat_subscribe_state,
    )
    while not stop.is_set():
        try:
            async with async_session_maker() as session:
                await dispatch_due(session, sender.send)
        except Exception:
            logger.exception("wechat reminder dispatch failed")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(
                stop.wait(), timeout=max(1, settings.wechat_subscribe_poll_seconds)
            )
