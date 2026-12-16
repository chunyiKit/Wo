"""植物养护浇水、施肥的个人一次性微信通知，不借用其他插件授权。

授权仅适用于登记后发生的本家庭下一条植物养护通知。队列和业务事务同时提交；
发送前持久化 claim，再复核到期日期、启用状态、成员身份和绑定。结果不明不重发。
"""

import asyncio
import contextlib
import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.core.config import settings
from app.core.database import async_session_maker
from app.models.membership import Membership
from app.models.plugin import InstalledPlugin
from app.models.user import User
from app.models.wechat_plant import WeChatPlantDelivery, WeChatPlantSubscription
from app.plugins.plant.models import Plant
from app.plugins.plant.service import local_today
from app.services.notification_prefs import notification_allowed
from app.services.wechat_subscribe_client import WeChatSendError, WeChatSubscribeClient

logger = logging.getLogger(__name__)
ACTIVE = ("armed", "sending")
TYPES = ("plant_water_due", "plant_fert_due")
MAX_ATTEMPTS = 3


def configured() -> bool:
    return bool(
        settings.wechat_subscribe_enabled
        and settings.wechat_app_id
        and settings.wechat_app_secret
        and settings.wechat_plant_template_id
    )


def current_status(row, user) -> str:
    if (
        row is None
        or row.openid != user.wechat_openid
        or row.app_id != settings.wechat_app_id
        or row.template_id != settings.wechat_plant_template_id
    ):
        return "none"
    return row.status


async def latest_for(session, user_id, family_id):
    return (
        await session.execute(
            select(WeChatPlantSubscription)
            .where(
                WeChatPlantSubscription.user_id == user_id,
                WeChatPlantSubscription.family_id == family_id,
            )
            .order_by(WeChatPlantSubscription.created_at.desc(), WeChatPlantSubscription.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


def care_fields(notification_type):
    return "water" if notification_type == "plant_water_due" else "fert"


def context_hash(item: Plant, notification_type: str) -> str:
    kind = care_fields(notification_type)
    fields = [
        getattr(item, kind + "_interval_days"),
        getattr(item, "next_" + kind + "_due"),
        getattr(item, "last_notified_" + kind + "_due"),
    ]
    return hashlib.sha256(json.dumps(fields, default=str).encode()).hexdigest()


async def stage(
    session: AsyncSession, item: Plant, notification_type: str, *, recipient_id, planned_date
) -> bool:
    """与本次浇水 / 施肥事件同事务登记，不回溯已发送过的历史事件。"""
    if not configured() or planned_date is None or notification_type not in TYPES:
        return False
    user = await session.get(User, recipient_id)
    if not user or not notification_allowed(user.notification_prefs, notification_type):
        return False
    grant = await latest_for(session, user.id, item.family_id)
    if current_status(grant, user) != "armed":
        return False
    session.add(
        WeChatPlantDelivery(
            subscription_id=grant.id,
            plant_id=item.id,
            notification_type=notification_type,
            planned_date=planned_date,
            context_hash=context_hash(item, notification_type),
        )
    )
    return True


async def stage_due(session, item, notification_type, planned_date):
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
        await stage(
            session, item, notification_type, recipient_id=user_id, planned_date=planned_date
        )


def message_data(item: Plant, delivery: WeChatPlantDelivery) -> dict:
    delta = (delivery.planned_date - local_today()).days
    care = "浇水" if delivery.notification_type == "plant_water_due" else "施肥"
    content = (
        f"{care}已逾期 {-delta} 天，请安排养护" if delta < 0 else f"今天该{care}了，请留意植株状态"
    )
    title = " ".join(item.name.split())[:15] + " · " + care
    return {
        "thing10": {"value": title[:20]},
        "thing2": {"value": content[:20]},
        "time3": {"value": delivery.planned_date.isoformat() + " 00:00"},
    }


async def _lock_context(session, candidate):
    # 与解绑、订阅和偏好修改同序：user → member → plant → installation → subscription → delivery。
    grant = await session.get(WeChatPlantSubscription, candidate.subscription_id)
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
            select(Plant)
            .where(Plant.id == candidate.plant_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if item is not None:
        installed = (
            await session.execute(
                select(InstalledPlugin.id)
                .where(
                    InstalledPlugin.family_id == item.family_id,
                    InstalledPlugin.plugin_id == "plant",
                    InstalledPlugin.enabled.is_(True),
                )
                .with_for_update()
            )
        ).first()
        if installed is None:
            item = None
    grant = (
        await session.execute(
            select(WeChatPlantSubscription)
            .where(WeChatPlantSubscription.id == candidate.subscription_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    row = (
        await session.execute(
            select(WeChatPlantDelivery)
            .where(WeChatPlantDelivery.id == candidate.id)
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
    if not item or item.family_id != grant.family_id or row.planned_date is None:
        return False
    kind = care_fields(row.notification_type)
    return bool(
        getattr(item, kind + "_interval_days")
        and getattr(item, "last_notified_" + kind + "_due") == row.planned_date
        and row.planned_date <= local_today()
        and row.context_hash == context_hash(item, row.notification_type)
    )


async def dispatch_pending(session: AsyncSession, sender) -> int:
    if not configured():
        return 0
    # 发送中丢失 worker 时，无法确认微信是否已接收，不自动再发。
    abandoned = list(
        (
            await session.execute(
                select(WeChatPlantDelivery).where(
                    WeChatPlantDelivery.status == "sending",
                    WeChatPlantDelivery.claimed_at < datetime.now(UTC) - timedelta(minutes=10),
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
                select(WeChatPlantDelivery)
                .where(WeChatPlantDelivery.status == "pending")
                .order_by(WeChatPlantDelivery.created_at, WeChatPlantDelivery.id)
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
            # 没有向微信发出请求，停用周期或改期不消耗这次授权。
            row.status, grant.status = "cancelled", "armed"
        else:
            try:
                await sender(
                    openid=grant.openid,
                    template_id=grant.template_id,
                    page=f"pages/index/index?plugin=plant&familyId={grant.family_id}",
                    data=message_data(item, row),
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
                logger.warning("wechat plant %s: status=%s code=%s", row.id, row.status, exc.code)
            except Exception:
                row.status, grant.status = "uncertain", "uncertain"
                logger.warning("wechat plant %s: unknown send result", row.id)
            else:
                row.status, grant.status, row.sent_at = "sent", "sent", datetime.now(UTC)
                row.error_code = None
                count += 1
        if grant:
            session.add(grant)
        session.add(row)
        await session.commit()
    return count


async def run_plant_wechat_loop(stop: asyncio.Event) -> None:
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
            logger.exception("wechat plant dispatch failed")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(
                stop.wait(), timeout=max(1, settings.wechat_subscribe_poll_seconds)
            )
