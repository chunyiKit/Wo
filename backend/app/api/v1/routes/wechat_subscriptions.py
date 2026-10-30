"""家庭纪念日的个人一次性微信提醒；所有读写均检查当前家庭成员身份。"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from app.api.deps import SessionDep
from app.core.auth import CurrentUserDep, parse_bearer
from app.core.config import settings
from app.core.errors import AppError, ErrorCode
from app.core.permissions import require_membership
from app.core.response import ok
from app.models.auth_session import AuthSession
from app.models.wechat_subscription import WeChatSubscription
from app.plugins.anniversary.models import Anniversary
from app.plugins.anniversary.service import next_occurrence
from app.services import anniversary_wechat as service
from app.services.auth import locked_user
from app.services.notification_prefs import notification_allowed
from app.services.session import CLIENT_MP, _hash_token

router = APIRouter(prefix="/families/{family_id}/plugins/anniversary", tags=["anniversary"])


class SubscribeRequest(BaseModel):
    request_id: UUID
    # 把授权面板显示的模板与登记结果绑定，配置切换时不能误记成新模板。
    template_id: str = Field(min_length=1, max_length=128)
    occurrence_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


async def _mp_user(session, current_user, authorization):
    token = parse_bearer(authorization)
    if not token:
        raise AppError(ErrorCode.UNAUTHORIZED, "请先在小程序登录", status_code=401)
    user = await locked_user(session, current_user.id, token)
    client = (
        await session.execute(
            select(AuthSession.client).where(
                AuthSession.token_hash == _hash_token(token),
                AuthSession.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if client != CLIENT_MP or not user.wechat_openid:
        raise AppError(ErrorCode.FORBIDDEN, "请先在小程序登录并绑定微信", status_code=403)
    return user


async def _event(session, family_id, event_id):
    event = (
        await session.execute(
            select(Anniversary)
            .where(
                Anniversary.id == event_id,
                Anniversary.family_id == family_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if event is None:
        raise AppError(ErrorCode.NOT_FOUND, "纪念日不存在", status_code=404)
    return event


@router.get("/wechat-subscriptions")
async def list_subscriptions(family_id: UUID, session: SessionDep, current_user: CurrentUserDep):
    await require_membership(session, current_user.id, family_id)
    today = service.local_today()
    events = list(
        (
            await session.execute(
                select(Anniversary).where(
                    Anniversary.family_id == family_id,
                )
            )
        )
        .scalars()
        .all()
    )
    rows = list(
        (
            await session.execute(
                select(WeChatSubscription)
                .where(
                    WeChatSubscription.user_id == current_user.id,
                    WeChatSubscription.family_id == family_id,
                    WeChatSubscription.occurrence_date >= today,
                )
                .order_by(WeChatSubscription.created_at.desc(), WeChatSubscription.id.desc())
            )
        )
        .scalars()
        .all()
    )
    states = []
    for event in events:
        occurrence = next_occurrence(event.event_date, today, is_lunar=event.is_lunar)
        row = next(
            (s for s in rows if s.anniversary_id == event.id and s.occurrence_date == occurrence),
            None,
        )
        states.append(
            {
                "anniversary_id": event.id,
                "occurrence_date": occurrence,
                "status": service.current_status(row, current_user),
            }
        )
    allowed = notification_allowed(current_user.notification_prefs, "anniversary_due")
    available = service.configured() and bool(current_user.wechat_openid) and allowed
    reason = (
        ""
        if available
        else (
            "请先绑定微信"
            if not current_user.wechat_openid
            else "请先在 Wo App 的通知设置中开启纪念日提醒"
            if not allowed
            else "微信提醒暂未开通，请稍后重试"
        )
    )
    return ok(
        {
            "available": available,
            "reason": reason,
            "template_id": settings.wechat_anniversary_template_id if available else "",
            "subscriptions": states,
        }
    )


@router.post("/dates/{event_id}/wechat-subscription")
async def subscribe(
    family_id: UUID,
    event_id: UUID,
    payload: SubscribeRequest,
    session: SessionDep,
    current_user: CurrentUserDep,
    authorization: Annotated[str | None, Header()] = None,
):
    user = await _mp_user(session, current_user, authorization)
    await require_membership(session, user.id, family_id)
    event = await _event(session, family_id, event_id)
    if not service.configured():
        raise AppError(ErrorCode.WECHAT_NOT_CONFIGURED, "微信提醒暂未开通", status_code=503)
    if not event.notify_enabled or not notification_allowed(
        user.notification_prefs, "anniversary_due"
    ):
        raise AppError(ErrorCode.VALIDATION_ERROR, "请先开启纪念日提醒", status_code=400)
    occurrence = next_occurrence(event.event_date, service.local_today(), is_lunar=event.is_lunar)
    if (
        payload.template_id != settings.wechat_anniversary_template_id
        or payload.occurrence_date != occurrence.isoformat()
    ):
        raise AppError(
            ErrorCode.VALIDATION_ERROR, "日期或提醒模板已变化，请刷新后重新订阅", status_code=409
        )
    existing = await session.get(WeChatSubscription, payload.request_id)
    if existing:
        if existing.user_id != user.id or existing.anniversary_id != event_id:
            raise AppError(ErrorCode.VALIDATION_ERROR, "这次授权记录不能重复使用", status_code=409)
        return ok({"status": service.current_status(existing, user)})
    latest = await service.latest_for(session, user.id, event_id, occurrence)
    if service.current_status(latest, user) in (*service.ACTIVE, "sent"):
        return ok({"status": latest.status})
    row = WeChatSubscription(
        id=payload.request_id,
        user_id=user.id,
        family_id=family_id,
        anniversary_id=event_id,
        occurrence_date=occurrence,
        app_id=settings.wechat_app_id,
        openid=user.wechat_openid,
        template_id=settings.wechat_anniversary_template_id,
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


@router.delete("/dates/{event_id}/wechat-subscription")
async def cancel(
    family_id: UUID,
    event_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
    authorization: Annotated[str | None, Header()] = None,
):
    user = await _mp_user(session, current_user, authorization)
    await require_membership(session, user.id, family_id)
    await _event(session, family_id, event_id)
    rows = list(
        (
            await session.execute(
                select(WeChatSubscription)
                .where(
                    WeChatSubscription.user_id == user.id,
                    WeChatSubscription.anniversary_id == event_id,
                    WeChatSubscription.status.in_(service.ACTIVE),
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
