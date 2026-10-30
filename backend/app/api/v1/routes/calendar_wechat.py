"""本人对本家庭下一条家历分配、到期或催办的微信订阅登记。"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from app.api.deps import SessionDep
from app.core.auth import CurrentUserDep
from app.core.config import settings
from app.core.errors import AppError, ErrorCode
from app.core.permissions import require_membership
from app.core.response import ok
from app.models.wechat_calendar import WeChatCalendarSubscription
from app.services import calendar_wechat as service
from app.services.notification_prefs import notification_allowed
from app.services.wechat_subscription_auth import mp_user

router = APIRouter(prefix="/families/{family_id}/plugins/calendar", tags=["calendar"])


class SubscribeRequest(BaseModel):
    request_id: UUID
    template_id: str = Field(min_length=1, max_length=128)


@router.get("/wechat-subscription")
async def status(family_id: UUID, session: SessionDep, current_user: CurrentUserDep):
    await require_membership(session, current_user.id, family_id)
    row = await service.latest_for(session, current_user.id, family_id)
    allowed = notification_allowed(current_user.notification_prefs, "calendar_assigned")
    available = service.configured() and bool(current_user.wechat_openid) and allowed
    reason = (
        ""
        if available
        else "请先绑定微信"
        if not current_user.wechat_openid
        else "请先在 Wo App 的通知设置中开启家历提醒"
        if not allowed
        else "微信家历提醒暂未开通，请稍后重试"
    )
    return ok(
        {
            "available": available,
            "reason": reason,
            "template_id": settings.wechat_calendar_template_id if available else "",
            "status": service.current_status(row, current_user),
        }
    )


@router.post("/wechat-subscription")
async def subscribe(
    family_id: UUID,
    payload: SubscribeRequest,
    session: SessionDep,
    current_user: CurrentUserDep,
    authorization: Annotated[str | None, Header()] = None,
):
    user = await mp_user(session, current_user, authorization)
    await require_membership(session, user.id, family_id)
    if not service.configured():
        raise AppError(ErrorCode.WECHAT_NOT_CONFIGURED, "微信家历提醒暂未开通", status_code=503)
    if not notification_allowed(user.notification_prefs, "calendar_assigned"):
        raise AppError(ErrorCode.VALIDATION_ERROR, "请先开启家历提醒", status_code=400)
    if payload.template_id != settings.wechat_calendar_template_id:
        raise AppError(
            ErrorCode.VALIDATION_ERROR, "提醒模板已变化，请刷新后重新订阅", status_code=409
        )
    existing = await session.get(WeChatCalendarSubscription, payload.request_id)
    if existing:
        if existing.user_id != user.id or existing.family_id != family_id:
            raise AppError(ErrorCode.VALIDATION_ERROR, "这次授权记录不能重复使用", status_code=409)
        return ok({"status": service.current_status(existing, user)})
    latest = await service.latest_for(session, user.id, family_id)
    if service.current_status(latest, user) in service.ACTIVE:
        return ok({"status": latest.status})
    row = WeChatCalendarSubscription(
        id=payload.request_id,
        user_id=user.id,
        family_id=family_id,
        app_id=settings.wechat_app_id,
        openid=user.wechat_openid,
        template_id=settings.wechat_calendar_template_id,
    )
    session.add(row)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise AppError(
            ErrorCode.VALIDATION_ERROR, "这次授权记录不能重复使用", status_code=409
        ) from exc
    return ok({"status": row.status})


@router.delete("/wechat-subscription")
async def cancel(
    family_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
    authorization: Annotated[str | None, Header()] = None,
):
    user = await mp_user(session, current_user, authorization)
    await require_membership(session, user.id, family_id)
    rows = list(
        (
            await session.execute(
                select(WeChatCalendarSubscription)
                .where(
                    WeChatCalendarSubscription.user_id == user.id,
                    WeChatCalendarSubscription.family_id == family_id,
                    WeChatCalendarSubscription.status.in_(service.ACTIVE),
                )
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        row.status = "cancelled"
        session.add(row)
    await session.commit()
    return ok({"cancelled": len(rows)})
