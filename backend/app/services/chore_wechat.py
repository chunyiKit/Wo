"""家务分配、催办的个人一次性微信通知，不借用纪念日授权。

授权仅适用于登记后发生的本家庭下一条家务通知。队列和业务事务同时提交；
发送前持久化 claim，再复核负责人、完成状态、成员身份和绑定。结果不明不重发。
"""

import asyncio
import contextlib
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.core.config import settings
from app.core.database import async_session_maker
from app.models.membership import Membership
from app.models.user import User
from app.models.wechat_chore import WeChatChoreDelivery, WeChatChoreSubscription
from app.plugins.chore.models import Chore
from app.services.notification_prefs import notification_allowed
from app.services.wechat_subscribe_client import WeChatSendError, WeChatSubscribeClient

logger = logging.getLogger(__name__)
ACTIVE = ("armed", "sending")
TYPES = ("chore_assigned", "chore_reminder")
MAX_ATTEMPTS = 3


def configured() -> bool:
    return bool(
        settings.wechat_subscribe_enabled
        and settings.wechat_app_id
        and settings.wechat_app_secret
        and settings.wechat_chore_template_id
    )


def current_status(row, user) -> str:
    if (
        row is None
        or row.openid != user.wechat_openid
        or row.app_id != settings.wechat_app_id
        or row.template_id != settings.wechat_chore_template_id
    ):
        return "none"
    return row.status


async def latest_for(session, user_id, family_id):
    return (
        await session.execute(
            select(WeChatChoreSubscription)
            .where(
                WeChatChoreSubscription.user_id == user_id,
                WeChatChoreSubscription.family_id == family_id,
            )
            .order_by(WeChatChoreSubscription.created_at.desc(), WeChatChoreSubscription.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def stage(session: AsyncSession, chore: Chore, notification_type: str) -> bool:
    """不锁定或消费授权，不 commit；回滚业务时不会留下幽灵通知。"""
    if not configured() or not chore.assigned_to or chore.done or notification_type not in TYPES:
        return False
    user = await session.get(User, chore.assigned_to)
    if not user or not notification_allowed(user.notification_prefs, notification_type):
        return False
    row = await latest_for(session, user.id, chore.family_id)
    if current_status(row, user) != "armed":
        return False
    session.add(
        WeChatChoreDelivery(
            subscription_id=row.id, chore_id=chore.id, notification_type=notification_type
        )
    )
    return True


def message_data(chore: Chore, executor: str, notification_type: str) -> dict:
    prefix = "新家务：" if notification_type == "chore_assigned" else "记得完成："

    def clean(value):
        return " ".join(value.split())

    return {
        "thing2": {"value": prefix + clean(chore.title)[: 20 - len(prefix)]},
        "thing18": {"value": clean(executor)[:20] or "家庭成员"},
    }


async def _lock_context(session, candidate):
    # 与解绑、订阅和偏好修改同序：user → member → chore → subscription → delivery。
    grant = await session.get(WeChatChoreSubscription, candidate.subscription_id)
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
    chore = (
        await session.execute(
            select(Chore)
            .where(Chore.id == candidate.chore_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    grant = (
        await session.execute(
            select(WeChatChoreSubscription)
            .where(WeChatChoreSubscription.id == candidate.subscription_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    row = (
        await session.execute(
            select(WeChatChoreDelivery)
            .where(WeChatChoreDelivery.id == candidate.id)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    return user, member, chore, grant, row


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


def _chore_valid(chore, grant):
    return bool(
        chore
        and not chore.done
        and chore.family_id == grant.family_id
        and chore.assigned_to == grant.user_id
    )


async def dispatch_pending(session: AsyncSession, sender) -> int:
    if not configured():
        return 0
    # 发送中丢失 worker 时，无法确认微信是否已接收，不自动再发。
    abandoned = list(
        (
            await session.execute(
                select(WeChatChoreDelivery).where(
                    WeChatChoreDelivery.status == "sending",
                    WeChatChoreDelivery.claimed_at < datetime.now(UTC) - timedelta(minutes=10),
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
                select(WeChatChoreDelivery)
                .where(WeChatChoreDelivery.status == "pending")
                .order_by(WeChatChoreDelivery.created_at, WeChatChoreDelivery.id)
                .limit(100)
            )
        )
        .scalars()
        .all()
    )
    count = 0
    for candidate in candidates:
        user, member, chore, grant, row = await _lock_context(session, candidate)
        if row is None or row.status != "pending":
            await session.commit()
            continue
        if (
            not _identity_valid(user, member, grant, row.notification_type)
            or grant.status != "armed"
            or not _chore_valid(chore, grant)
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
        user, member, chore, grant, row = await _lock_context(session, candidate)
        if row is None or row.status != "sending":
            await session.commit()
            continue
        if not _identity_valid(user, member, grant, row.notification_type):
            row.status = "cancelled"
            if grant and grant.status == "sending":
                grant.status = "cancelled"
        elif grant.status != "sending":
            row.status = "cancelled"
        elif not _chore_valid(chore, grant):
            # 没有向微信发出请求，完成或改派不消耗这次授权。
            row.status, grant.status = "cancelled", "armed"
        else:
            try:
                await sender(
                    openid=grant.openid,
                    template_id=grant.template_id,
                    page=f"pages/index/index?plugin=chore&familyId={grant.family_id}",
                    data=message_data(chore, member.display_name, row.notification_type),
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
                logger.warning("wechat chore %s: status=%s code=%s", row.id, row.status, exc.code)
            except Exception:
                row.status, grant.status = "uncertain", "uncertain"
                logger.warning("wechat chore %s: unknown send result", row.id)
            else:
                row.status, grant.status, row.sent_at = "sent", "sent", datetime.now(UTC)
                row.error_code = None
                count += 1
        if grant:
            session.add(grant)
        session.add(row)
        await session.commit()
    return count


async def run_chore_wechat_loop(stop: asyncio.Event) -> None:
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
            logger.exception("wechat chore dispatch failed")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(
                stop.wait(), timeout=max(1, settings.wechat_subscribe_poll_seconds)
            )
