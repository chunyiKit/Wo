"""Application errors and global exception handlers.

Raise `AppError` anywhere in routes/services to short-circuit with a structured
error response. The registered handlers also catch FastAPI's `HTTPException`
and `RequestValidationError`, mapping them into the same envelope so the client
sees a consistent shape regardless of where the failure originated.
"""

import logging

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)


# Error codes — keep this list in sync with docs/backend-contract.md §4.6.
class ErrorCode:
    UNAUTHORIZED = "UNAUTHORIZED"
    REGISTRATION_REQUIRED = "REGISTRATION_REQUIRED"
    FORBIDDEN = "FORBIDDEN"
    NOT_FOUND = "NOT_FOUND"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    FAMILY_NOT_FOUND = "FAMILY_NOT_FOUND"
    INVITATION_EXPIRED = "INVITATION_EXPIRED"
    INVITATION_INVALID = "INVITATION_INVALID"
    PLUGIN_ALREADY_INSTALLED = "PLUGIN_ALREADY_INSTALLED"
    LAYOUT_CONFLICT = "LAYOUT_CONFLICT"
    ALREADY_MEMBER = "ALREADY_MEMBER"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    INVALID_IMAGE = "INVALID_IMAGE"
    RATE_LIMIT = "RATE_LIMIT"
    INTERNAL = "INTERNAL"
    # ---- Direct media URLs (微信小程序直链) --------------------------------
    # The deployment's storage backend can't mint presigned URLs (e.g. local
    # disk in dev/tests). Callers that *require* a headerless URL — the mini
    # program's <image>, which cannot send Authorization — get this instead of
    # a broken URL, so they can degrade to a placeholder rather than a blank.
    STORAGE_NO_DIRECT_URL = "STORAGE_NO_DIRECT_URL"
    # ---- Direct upload to COS (微信小程序 / 大文件直传) ---------------------
    # The client got a presigned POST ticket but the object never landed (or
    # landed under a different key) — retry the upload, don't retry blindly.
    DIRECT_UPLOAD_MISSING = "DIRECT_UPLOAD_MISSING"
    # ---- WeChat Mini Program (微信小程序) ----------------------------------
    # Server lacks (or has wrong) AppID / AppSecret — an operator fix, not the
    # user's, so it must never read like "you did something wrong".
    WECHAT_NOT_CONFIGURED = "WECHAT_NOT_CONFIGURED"
    # The `wx.login()` code was consumed, stale, or forged.
    WECHAT_CODE_INVALID = "WECHAT_CODE_INVALID"
    # WeChat upstream unreachable / returned something we don't model.
    WECHAT_UPSTREAM = "WECHAT_UPSTREAM"
    # The openid is already bound to a *different* Wo account.
    WECHAT_OPENID_BOUND = "WECHAT_OPENID_BOUND"


class AppError(Exception):
    """Domain error with a structured payload.

    Example:
        raise AppError(ErrorCode.FAMILY_NOT_FOUND, "家庭不存在或已解散",
                       status_code=404, details={"family_id": fid})
    """

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = status.HTTP_400_BAD_REQUEST,
        details: dict | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details


# Map HTTP status codes from raw HTTPException → our error code catalog.
_HTTP_STATUS_TO_CODE: dict[int, str] = {
    status.HTTP_401_UNAUTHORIZED: ErrorCode.UNAUTHORIZED,
    status.HTTP_403_FORBIDDEN: ErrorCode.FORBIDDEN,
    status.HTTP_404_NOT_FOUND: ErrorCode.NOT_FOUND,
    status.HTTP_413_CONTENT_TOO_LARGE: ErrorCode.FILE_TOO_LARGE,
    status.HTTP_429_TOO_MANY_REQUESTS: ErrorCode.RATE_LIMIT,
    status.HTTP_500_INTERNAL_SERVER_ERROR: ErrorCode.INTERNAL,
}


def _error_body(code: str, message: str, details: dict | None = None) -> dict:
    """Shape a JSON body that matches `ApiResponse` with `success=False`."""
    return {
        "success": False,
        "data": None,
        "error": {"code": code, "message": message, "details": details},
        "meta": None,
    }


def register_exception_handlers(app: FastAPI) -> None:
    """Attach global handlers so all errors come out wrapped in the envelope."""

    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_body(exc.code, exc.message, exc.details),
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_exc(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _HTTP_STATUS_TO_CODE.get(exc.status_code, "ERROR")
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_body(code, str(exc.detail)),
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        if request.url.path.startswith("/api/v1/auth/"):
            # Pydantic includes submitted input (possibly the entire body) in errors.
            # Never echo or log passwords, tokens or recovery codes on malformed input.
            errors = [{"type": error["type"], "loc": error["loc"]} for error in errors]
        logger.warning(
            "validation 422: %s %s errors=%s",
            request.method,
            request.url.path,
            errors,
        )
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=_error_body(
                ErrorCode.VALIDATION_ERROR,
                "请求参数错误",
                {"errors": errors},
            ),
        )
