"""家历分配、到期、催办的个人一次性微信通知，不借用其他插件授权。

授权仅适用于登记后发生的本家庭下一条家历通知。队列和业务事务同时提交；
发送前持久化 claim，再复核负责人、完成状态、成员身份和绑定。结果不明不重发。
"""

import asyncio
import contextlib
import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.core.config import settings
from app.core.database import async_session_maker
from app.models.membership import Membership
from app.models.user import User
from app.models.wechat_calendar import WeChatCalendarDelivery, WeChatCalendarSubscription
from app.plugins.calendar.models import CalendarItem
from app.plugins.calendar.service import local_today, next_occurrence
from app.services.membership import historical_member_info, member_info_map
from app.services.notification_prefs import notification_allowed
from app.services.wechat_subscribe_client import WeChatSendError, WeChatSubscribeClient

logger = logging.getLogger(__name__)
ACTIVE = ("armed", "sending")
TYPES = ("calendar_assigned", "calendar_remind", "calendar_due")
MAX_ATTEMPTS = 3


def configured() -> bool:
    return bool(
        settings.wechat_subscribe_enabled
        and settings.wechat_app_id
        and settings.wechat_app_secret
        and settings.wechat_calendar_template_id
    )


def current_status(row, user) -> str:
    if (
        row is None
        or row.openid != user.wechat_openid
        or row.app_id != settings.wechat_app_id
        or row.template_id != settings.wechat_calendar_template_id
    ):
        return "none"
    return row.status


async def latest_for(session, user_id, family_id):
    return (
        await session.execute(
            select(WeChatCalendarSubscription)
            .where(
                WeChatCalendarSubscription.user_id == user_id,
                WeChatCalendarSubscription.family_id == family_id,
            )
            .order_by(
                WeChatCalendarSubscription.created_at.desc(), WeChatCalendarSubscription.id.desc()
            )
            .limit(1)
        )
    ).scalar_one_or_none()


def context_hash(item: CalendarItem, notification_type: str) -> str:
    fields = [item.event_date, item.all_day, item.start_minute, item.repeat, item.assigned_to]
    if notification_type == "calendar_due":
        fields.extend([item.notify_enabled, item.notify_days_before])
    return hashlib.sha256(json.dumps(fields, default=str).encode()).hexdigest()


async def stage(
    session: AsyncSession,
    item: CalendarItem,
    notification_type: str,
    *,
    recipient_id=None,
    today=None,
) -> bool:
    """业务事务内登记通知；触发时间入库，跨日重试不改变无日期待办的默认日期。"""
    recipient_id = recipient_id or item.assigned_to
    if not configured() or not recipient_id or item.done or notification_type not in TYPES:
        return False
    user = await session.get(User, recipient_id)
    if not user or not notification_allowed(user.notification_prefs, notification_type):
        return False
    grant = await latest_for(session, user.id, item.family_id)
    if current_status(grant, user) != "armed":
        return False
    planned = (
        next_occurrence(item.event_date, item.repeat, today or local_today())
        if item.event_date
        else None
    )
    session.add(
        WeChatCalendarDelivery(
            subscription_id=grant.id,
            item_id=item.id,
            notification_type=notification_type,
            planned_date=planned,
            context_hash=context_hash(item, notification_type),
        )
    )
    return True


async def stage_due(session, item, *, today):
    members = list(
        (
            await session.execute(
                select(Membership.user_id).where(
                    Membership.family_id == item.family_id, Membership.status == "active"
                )
            )
        ).scalars()
    )
    for user_id in members:
        await stage(session, item, "calendar_due", recipient_id=user_id, today=today)


def message_data(item: CalendarItem, executor: str, delivery: WeChatCalendarDelivery) -> dict:
    def clean(value):
        return " ".join(value.split())

    if delivery.planned_date:
        minute = item.start_minute if not item.all_day and item.start_minute is not None else 0
        planned = f"{delivery.planned_date.isoformat()} {minute // 60:02d}:{minute % 60:02d}"
        prefix = "全天·" if item.all_day or item.start_minute is None else ""
    else:
        # 用户约定：无日期待办采用通知触发当天；取已持久化的触发时间，不取重试时间。
        planned = delivery.created_at.astimezone(ZoneInfo("Asia/Shanghai")).strftime(
            "%Y-%m-%d %H:%M"
        )
        prefix = "待办·"
    return {
        "thing10": {"value": prefix + clean(item.title)[: 20 - len(prefix)]},
        "time14": {"value": planned},
        "thing18": {"value": clean(executor)[:20] or "未指派"},
    }


async def _lock_context(session, candidate):
    # 与解绑、订阅和偏好修改同序：user → member → calendar → subscription → delivery。
    grant = await session.get(WeChatCalendarSubscription, candidate.subscription_id)
    if grant is None:
        return None, None, None, None, None
    user = (
        await session.execute(
            select(User)
            .where(User.id == grant.user_id)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    member = (
        await session.execute(
            select(Membership)
            .where(
                Membership.user_id == grant.user_id,
                Membership.family_id == grant.family_id,
                Membership.status == "active",
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    item = (
        await session.execute(
            select(CalendarItem)
            .where(CalendarItem.id == candidate.item_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    grant = (
        await session.execute(
            select(WeChatCalendarSubscription)
            .where(WeChatCalendarSubscription.id == candidate.subscription_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    row = (
        await session.execute(
            select(WeChatCalendarDelivery)
            .where(WeChatCalendarDelivery.id == candidate.id)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    return user, member, item, grant, row


def _identity_valid(user, member, grant, notification_type):
    return bool(
        user
        and user.deleted_at is None
        and user.password_hash
        and member
        and grant
        and current_status(grant, user) != "none"
        and notification_type in TYPES
        and notification_allowed(user.notification_prefs, notification_type)
    )


def _item_valid(item, grant, row):
    if not (
        item
        and not item.done
        and item.family_id == grant.family_id
        and row.context_hash == context_hash(item, row.notification_type)
    ):
        return False
    if row.notification_type != "calendar_due":
        return item.assigned_to == grant.user_id
    today = local_today()
    return bool(
        item.event_date
        and item.notify_enabled
        and row.planned_date
        and next_occurrence(item.event_date, item.repeat, today) == row.planned_date
        and 0 <= (row.planned_date - today).days <= item.notify_days_before
    )


async def dispatch_pending(session: AsyncSession, sender) -> int:
    if not configured():
        return 0
    # 发送中丢失 worker 时，无法确认微信是否已接收，不自动再发。
    abandoned = list(
        (
            await session.execute(
                select(WeChatCalendarDelivery).where(
                    WeChatCalendarDelivery.status == "sending",
                    WeChatCalendarDelivery.claimed_at < datetime.now(UTC) - timedelta(minutes=10),
                )
            )
        )
        .scalars()
        .all()
    )
    for candidate in abandoned:
        _, _, _, grant, row = await _lock_context(session, candidate)
        if row and row.status == "sending":
            row.status = "uncertain"
            if grant and grant.status == "sending":
                grant.status = "uncertain"
                session.add(grant)
            session.add(row)
        await session.commit()
    candidates = list(
        (
            await session.execute(
                select(WeChatCalendarDelivery)
                .where(WeChatCalendarDelivery.status == "pending")
                .order_by(WeChatCalendarDelivery.created_at, WeChatCalendarDelivery.id)
                .limit(100)
            )
        )
        .scalars()
        .all()
    )
    count = 0
    for candidate in candidates:
        user, member, item, grant, row = await _lock_context(session, candidate)
        if row is None or row.status != "pending":
            await session.commit()
            continue
        if (
            not _identity_valid(user, member, grant, row.notification_type)
            or grant.status != "armed"
            or not _item_valid(item, grant, row)
        ):
            row.status = "cancelled"
            session.add(row)
            await session.commit()
            continue
        grant.status, row.status = "sending", "sending"
        row.claimed_at, row.attempts = datetime.now(UTC), row.attempts + 1
        session.add(grant)
        session.add(row)
        await session.commit()
        user, member, item, grant, row = await _lock_context(session, candidate)
        if row is None or row.status != "sending":
            await session.commit()
            continue
        if not _identity_valid(user, member, grant, row.notification_type):
            row.status = "cancelled"
            if grant and grant.status == "sending":
                grant.status = "cancelled"
        elif grant.status != "sending":
            row.status = "cancelled"
        elif not _item_valid(item, grant, row):
            # 没有向微信发出请求，完成或改派不消耗这次授权。
            row.status, grant.status = "cancelled", "armed"
        else:
            try:
                members = await member_info_map(session, item.family_id)
                info = historical_member_info(members, item.assigned_to)
                executor = info.name if info else "未指派"
                await sender(
                    openid=grant.openid,
                    template_id=grant.template_id,
                    page=f"pages/index/index?plugin=calendar&familyId={grant.family_id}",
                    data=message_data(item, executor, row),
                )
            except WeChatSendError as exc:
                row.error_code = exc.code
                if exc.uncertain:
                    row.status = "uncertain"
                elif exc.code == 43101:
                    row.status = "needs_authorization"
                elif exc.code in (None, -1, 43108, 45009, 45011) and row.attempts < MAX_ATTEMPTS:
                    row.status = "pending"
                else:
                    row.status = "failed"
                grant.status = "armed" if row.status == "pending" else row.status
                logger.warning(
                    "wechat calendar %s: status=%s code=%s", row.id, row.status, exc.code
                )
            except Exception:
                row.status, grant.status = "uncertain", "uncertain"
                logger.warning("wechat calendar %s: unknown send result", row.id)
            else:
                row.status, grant.status, row.sent_at = "sent", "sent", datetime.now(UTC)
                row.error_code = None
                count += 1
        if grant:
            session.add(grant)
        session.add(row)
        await session.commit()
    return count


async def run_calendar_wechat_loop(stop: asyncio.Event) -> None:
    client = WeChatSubscribeClient(
        settings.wechat_app_id,
        settings.wechat_app_secret,
        timeout=settings.wechat_timeout_seconds,
        state=settings.wechat_subscribe_state,
    )
    while not stop.is_set():
        try:
            async with async_session_maker() as session:
                await dispatch_pending(session, client.send)
        except Exception:
            logger.exception("wechat calendar dispatch failed")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(
                stop.wait(), timeout=max(1, settings.wechat_subscribe_poll_seconds)
            )
