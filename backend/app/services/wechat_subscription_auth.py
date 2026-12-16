"""订阅登记必须来自仍有效、已绑定微信的小程序会话。"""

from sqlmodel import select

from app.core.auth import parse_bearer
from app.core.errors import AppError, ErrorCode
from app.models.auth_session import AuthSession
from app.services.auth import locked_user
from app.services.session import CLIENT_MP, _hash_token


async def mp_user(session, current_user, authorization):
    token = parse_bearer(authorization)
    if not token:
        raise AppError(ErrorCode.UNAUTHORIZED, "请先在小程序登录", status_code=401)
    user = await locked_user(session, current_user.id, token)
    client = (
        await session.execute(
            select(AuthSession.client).where(
                AuthSession.token_hash == _hash_token(token), AuthSession.user_id == user.id
            )
        )
    ).scalar_one_or_none()
    if client != CLIENT_MP or not user.wechat_openid:
        raise AppError(ErrorCode.FORBIDDEN, "请先在小程序登录并绑定微信", status_code=403)
    return user
