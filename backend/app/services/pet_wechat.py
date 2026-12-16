"""宠物照护到期、逾期的个人一次性微信通知，不借用其他插件授权。

授权仅适用于登记后发生的本家庭下一条宠物照护通知。队列和业务事务同时提交；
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
from app.models.pet import Pet
from app.models.plugin import InstalledPlugin
from app.models.user import User
from app.models.wechat_pet import WeChatPetDelivery, WeChatPetSubscription
from app.plugins.pet.models import PetCarePlan
from app.plugins.pet.service import local_today
from app.services.notification_prefs import notification_allowed
from app.services.wechat_subscribe_client import WeChatSendError, WeChatSubscribeClient

logger = logging.getLogger(__name__)
ACTIVE = ("armed", "sending")
TYPES = ("pet_care_due",)
MAX_ATTEMPTS = 3


def configured() -> bool:
    return bool(
        settings.wechat_subscribe_enabled
        and settings.wechat_app_id
        and settings.wechat_app_secret
        and settings.wechat_pet_template_id
    )


def current_status(row, user) -> str:
    if (
        row is None
        or row.openid != user.wechat_openid
        or row.app_id != settings.wechat_app_id
        or row.template_id != settings.wechat_pet_template_id
    ):
        return "none"
    return row.status


async def latest_for(session, user_id, family_id):
    return (
        await session.execute(
            select(WeChatPetSubscription)
            .where(
                WeChatPetSubscription.user_id == user_id,
                WeChatPetSubscription.family_id == family_id,
            )
            .order_by(WeChatPetSubscription.created_at.desc(), WeChatPetSubscription.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


def context_hash(item: PetCarePlan, notification_type: str) -> str:
    fields = [item.next_due_date, item.active, item.pet_id]
    return hashlib.sha256(json.dumps(fields, default=str).encode()).hexdigest()


async def stage(
    session: AsyncSession, item: PetCarePlan, notification_type: str, *, recipient_id
) -> bool:
    """与本次到期 / 逾期事件同事务登记，不回溯已发送过的历史事件。"""
    if not configured() or not item.active or notification_type not in TYPES:
        return False
    user = await session.get(User, recipient_id)
    if not user or not notification_allowed(user.notification_prefs, notification_type):
        return False
    grant = await latest_for(session, user.id, item.family_id)
    if current_status(grant, user) != "armed":
        return False
    session.add(
        WeChatPetDelivery(
            subscription_id=grant.id,
            plan_id=item.id,
            notification_type=notification_type,
            planned_date=item.next_due_date,
            context_hash=context_hash(item, notification_type),
        )
    )
    return True


async def stage_due(session, item, notification_type):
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
        await stage(session, item, notification_type, recipient_id=user_id)


def message_data(item: PetCarePlan, delivery: WeChatPetDelivery, pet: Pet) -> dict:
    delta = (delivery.planned_date - local_today()).days
    content = f"已逾期 {-delta} 天，请安排照护" if delta < 0 else "今天到期，请安排照护"
    # 微信 thing 字段最多 20 字；保留宠物和事项各自的可辨识片段。
    pet_name = " ".join(pet.name.split())[:8]
    title = f"{pet_name} · {' '.join(item.name.split())}"
    return {
        "thing10": {"value": title[:20]},
        "thing2": {"value": content[:20]},
        "time3": {"value": delivery.planned_date.isoformat() + " 00:00"},
    }


async def _lock_context(session, candidate):
    # 与解绑、订阅和偏好修改同序：user → member → plan → pet → subscription → delivery。
    grant = await session.get(WeChatPetSubscription, candidate.subscription_id)
    if grant is None:
        return None, None, None, None, None, None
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
            select(PetCarePlan)
            .where(PetCarePlan.id == candidate.plan_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    pet = None
    if item is not None:
        pet = (
            await session.execute(
                select(Pet)
                .where(Pet.id == item.pet_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        installed = (
            await session.execute(
                select(InstalledPlugin.id).where(
                    InstalledPlugin.family_id == item.family_id,
                    InstalledPlugin.plugin_id == "pet",
                    InstalledPlugin.enabled.is_(True),
                )
            )
        ).first()
        if installed is None:
            pet = None
    grant = (
        await session.execute(
            select(WeChatPetSubscription)
            .where(WeChatPetSubscription.id == candidate.subscription_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    row = (
        await session.execute(
            select(WeChatPetDelivery)
            .where(WeChatPetDelivery.id == candidate.id)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    return user, member, item, grant, row, pet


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


def _item_valid(item, grant, row, pet):
    return bool(
        item
        and item.active
        and pet
        and pet.archived_at is None
        and pet.family_id == item.family_id == grant.family_id
        and row.planned_date == item.next_due_date
        and item.next_due_date is not None
        and item.next_due_date <= local_today()
        and row.context_hash == context_hash(item, row.notification_type)
    )


async def dispatch_pending(session: AsyncSession, sender) -> int:
    if not configured():
        return 0
    # 发送中丢失 worker 时，无法确认微信是否已接收，不自动再发。
    abandoned = list(
        (
            await session.execute(
                select(WeChatPetDelivery).where(
                    WeChatPetDelivery.status == "sending",
                    WeChatPetDelivery.claimed_at < datetime.now(UTC) - timedelta(minutes=10),
                )
            )
        )
        .scalars()
        .all()
    )
    for candidate in abandoned:
        _, _, _, grant, row, _ = await _lock_context(session, candidate)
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
                select(WeChatPetDelivery)
                .where(WeChatPetDelivery.status == "pending")
                .order_by(WeChatPetDelivery.created_at, WeChatPetDelivery.id)
                .limit(100)
            )
        )
        .scalars()
        .all()
    )
    count = 0
    for candidate in candidates:
        user, member, item, grant, row, pet = await _lock_context(session, candidate)
        if row is None or row.status != "pending":
            await session.commit()
            continue
        if (
            not _identity_valid(user, member, grant, row.notification_type)
            or grant.status != "armed"
            or not _item_valid(item, grant, row, pet)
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
        user, member, item, grant, row, pet = await _lock_context(session, candidate)
        if row is None or row.status != "sending":
            await session.commit()
            continue
        if not _identity_valid(user, member, grant, row.notification_type):
            row.status = "cancelled"
            if grant and grant.status == "sending":
                grant.status = "cancelled"
        elif grant.status != "sending":
            row.status = "cancelled"
        elif not _item_valid(item, grant, row, pet):
            # 没有向微信发出请求，暂停或改期不消耗这次授权。
            row.status, grant.status = "cancelled", "armed"
        else:
            try:
                await sender(
                    openid=grant.openid,
                    template_id=grant.template_id,
                    page=(
                        f"pages/index/index?plugin=pet&familyId={grant.family_id}"
                        f"&petId={item.pet_id}"
                    ),
                    data=message_data(item, row, pet),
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
                logger.warning("wechat pet %s: status=%s code=%s", row.id, row.status, exc.code)
            except Exception:
                row.status, grant.status = "uncertain", "uncertain"
                logger.warning("wechat pet %s: unknown send result", row.id)
            else:
                row.status, grant.status, row.sent_at = "sent", "sent", datetime.now(UTC)
                row.error_code = None
                count += 1
        if grant:
            session.add(grant)
        session.add(row)
        await session.commit()
    return count


async def run_pet_wechat_loop(stop: asyncio.Event) -> None:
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
            logger.exception("wechat pet dispatch failed")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(
                stop.wait(), timeout=max(1, settings.wechat_subscribe_poll_seconds)
            )
