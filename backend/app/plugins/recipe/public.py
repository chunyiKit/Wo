"""Public H5 endpoints for shared family recipe menus & dish ordering.

Mounted at root (`/s/recipe/...`, outside `/api/v1`) so QR payloads stay short
and easy to scan. No login required; access is gated solely by an active
unrevoked capability token in `recipe_family_shares`.

Privacy boundary:
- Never exposes `steps`, `created_by`, author names/avatars, or `family_id`.
- Only serves menu metadata, ingredients, optional note, covers, and dish
  ordering scoped strictly to the shared family.
"""

import hashlib
import html
import json
from functools import lru_cache
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Request
from sqlmodel import select
from starlette.responses import HTMLResponse, Response

from app.api.deps import SessionDep
from app.core.errors import AppError, ErrorCode
from app.core.rate_limit import SlidingWindowRateLimiter, client_ip
from app.core.response import ApiResponse, ok
from app.plugins.recipe.models import (
    DEFAULT_TAGS,
    Recipe,
    RecipeOrderPublicCreate,
    RecipeOrderPublicReceipt,
)
from app.plugins.recipe.service import (
    build_public_order_receipt,
    create_public_order,
    get_active_share_by_token,
    serve_recipe_cover,
)

public_router = APIRouter(prefix="/s/recipe", tags=["recipe-public"])

_TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"

# Warm cover placeholder tints — matches `lib/features/plugins/recipe/recipe_style.dart`.
_COVER_TINTS = (
    "#FCE4D4",
    "#E8D4A8",
    "#F0C4B4",
    "#D6DCC8",
    "#E8DCC8",
)

# Per-IP / per-token rate limiters (generous enough for menus with dozens of covers).
_share_page_limiter = SlidingWindowRateLimiter(max_hits=60, window_seconds=60)
_share_cover_limiter = SlidingWindowRateLimiter(max_hits=300, window_seconds=60)
_share_order_ip_limiter = SlidingWindowRateLimiter(max_hits=20, window_seconds=60)
_share_order_token_limiter = SlidingWindowRateLimiter(max_hits=10, window_seconds=60)

_HTML_SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex, nofollow",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": (
        "default-src 'none'; "
        "connect-src 'self'; "
        "img-src 'self' https: data:; "
        "style-src 'unsafe-inline'; "
        "script-src 'unsafe-inline'; "
        "base-uri 'none'; "
        "frame-ancestors 'none'"
    ),
}

_MEDIA_SECURITY_HEADERS = {
    "X-Robots-Tag": "noindex, nofollow",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


@lru_cache(maxsize=4)
def _load_template(name: str) -> str:
    return (_TEMPLATES_DIR / name).read_text(encoding="utf-8")


def _recipe_tint(seed: str) -> str:
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    return _COVER_TINTS[digest[0] % len(_COVER_TINTS)]


def _safe_json_for_script(data: object) -> str:
    """Serialize JSON safe to embed inside a `<script type="application/json">` tag."""
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return (
        raw.replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _ordered_categories(recipes: list[Recipe]) -> list[str]:
    present = {r.category for r in recipes if r.category}
    ordered = [c for c in DEFAULT_TAGS if c in present]
    extras = sorted(c for c in present if c not in DEFAULT_TAGS)
    return [*ordered, *extras]


def _render_status_page(
    *, title: str, message: str, icon: str, status_code: int
) -> HTMLResponse:
    tpl = _load_template("not_found.html")
    body = (
        tpl.replace("__TITLE__", html.escape(title, quote=True))
        .replace("__MESSAGE__", html.escape(message, quote=True))
        .replace("__ICON__", html.escape(icon, quote=True))
    )
    return HTMLResponse(
        content=body,
        status_code=status_code,
        headers=_HTML_SECURITY_HEADERS,
    )


def _render_category_chips(categories: list[str]) -> str:
    chips = [
        '<button class="cat-chip" type="button" data-cat="" aria-pressed="true">全部</button>'
    ]
    for cat in categories:
        esc = html.escape(cat, quote=True)
        chips.append(
            f'<button class="cat-chip" type="button" data-cat="{esc}" '
            f'aria-pressed="false">{esc}</button>'
        )
    return "\n        ".join(chips)


def _render_dots_html(level: int) -> str:
    parts = [
        '<span class="dot on"></span>' if i <= level else '<span class="dot"></span>'
        for i in range(1, 4)
    ]
    return f'<span class="dots" aria-hidden="true">{"".join(parts)}</span>'


def _render_recipe_cards(items: list[dict]) -> str:
    cards: list[str] = []
    for idx, item in enumerate(items):
        name_esc = html.escape(item["name"], quote=True)
        emoji_esc = html.escape(item["emoji"] or "🍳", quote=True)
        tint_esc = html.escape(item["tint"], quote=True)
        cat_html = (
            f'<span class="cover-cat">{html.escape(item["category"], quote=True)}</span>'
            if item["category"]
            else ""
        )
        img_html = (
            f'<img src="{html.escape(item["cover_url"], quote=True)}" '
            f'alt="{name_esc}" loading="lazy" decoding="async">'
            if item["cover_url"]
            else ""
        )
        minutes = item["minutes"]
        time_text = f"{minutes}分钟" if minutes > 0 else "—"
        dots_html = _render_dots_html(item["difficulty"])
        id_esc = html.escape(item["id"], quote=True)
        cards.append(
            f'<article class="card" data-idx="{idx}" data-id="{id_esc}">'
            f'<button class="card-main" type="button" data-idx="{idx}">'
            f'<div class="cover" style="background-color:{tint_esc}">'
            f'<span class="cover-emoji" aria-hidden="true">{emoji_esc}</span>'
            f"{img_html}{cat_html}"
            f"</div>"
            f'<div class="card-body">'
            f'<h2 class="card-name">{name_esc}</h2>'
            f'<div class="card-meta">'
            f'<span class="meta-time">⏱ {html.escape(time_text, quote=True)}</span>'
            f"{dots_html}"
            f"</div>"
            f"</div>"
            f"</button>"
            f'<div class="card-order">'
            f'<button class="order-add" type="button" data-action="add" data-idx="{idx}" '
            f'aria-label="点一道{name_esc}">+ 点这道</button>'
            f'<div class="stepper" hidden>'
            f'<button class="step-btn" type="button" data-action="dec" data-idx="{idx}" '
            f'aria-label="减少{name_esc}">−</button>'
            f'<span class="step-qty" aria-live="polite">1</span>'
            f'<button class="step-btn step-plus" type="button" data-action="inc" data-idx="{idx}" '
            f'aria-label="增加{name_esc}">+</button>'
            f"</div>"
            f"</div>"
            f"</article>"
        )
    return "\n      ".join(cards)


def _serialize_public_recipe(row: Recipe, token: str) -> dict:
    """Strictly whitelist read-only menu fields (no steps, no author, no family id)."""
    ingredients = [
        {
            "name": str(ing.get("name", "")).strip(),
            "amount": str(ing.get("amount", "")).strip(),
        }
        for ing in (row.ingredients or [])
        if isinstance(ing, dict) and str(ing.get("name", "")).strip()
    ]
    cover_url = (
        f"/s/recipe/{token}/covers/{row.id}?v={row.cover_version}"
        if row.cover_storage_key is not None
        else None
    )
    return {
        "id": str(row.id),
        "name": row.name,
        "emoji": row.emoji or "🍳",
        "category": row.category or "",
        "minutes": row.minutes,
        "difficulty": row.difficulty,
        "servings": row.servings,
        "note": (row.note or "").strip(),
        "ingredients": ingredients,
        "cover_url": cover_url,
        "tint": _recipe_tint(row.name or row.emoji or "🍳"),
    }


@public_router.get("/{token}", response_class=HTMLResponse)
async def view_shared_menu(
    token: str,
    request: Request,
    session: SessionDep,
) -> HTMLResponse:
    """Render the family's read-only H5 menu page."""
    if not _share_page_limiter.check(client_ip(request)):
        return _render_status_page(
            title="访问过于频繁",
            message="请稍后再扫码或刷新查看菜单。",
            icon="⏳",
            status_code=429,
        )

    share = await get_active_share_by_token(session, token)
    if share is None:
        return _render_status_page(
            title="菜单分享已关闭",
            message="该菜谱链接不存在或已被主人关闭，请联系对方重新分享。",
            icon="🔒",
            status_code=404,
        )

    stmt = (
        select(Recipe)
        .where(Recipe.family_id == share.family_id)
        .order_by(Recipe.created_at.desc())
    )
    rows = list((await session.execute(stmt)).scalars().all())
    categories = _ordered_categories(rows)
    items = [_serialize_public_recipe(r, share.token) for r in rows]

    tpl = _load_template("menu.html")
    count_label = f"共 {len(items)} 道菜"
    page_title = "家庭菜单"
    page_desc = f"手机扫码浏览全部家常菜并点餐（{count_label}）"
    has_items = len(items) > 0
    order_url = f"/s/recipe/{share.token}/orders"

    rendered = (
        tpl.replace("__PAGE_TITLE__", html.escape(page_title, quote=True))
        .replace("__PAGE_DESC__", html.escape(page_desc, quote=True))
        .replace("__COUNT_LABEL__", html.escape(count_label, quote=True))
        .replace("__ORDER_URL__", html.escape(order_url, quote=True))
        .replace("__TOOLBAR_HIDDEN__", "" if has_items else "hidden")
        .replace("__CATS_HIDDEN__", "" if categories else "hidden")
        .replace("__CATEGORY_CHIPS__", _render_category_chips(categories))
        .replace("__RECIPE_CARDS__", _render_recipe_cards(items))
        .replace("__EMPTY_HIDDEN__", "hidden" if has_items else "")
        .replace("__EMPTY_TITLE__", "还没有菜谱" if not has_items else "")
        .replace("__EMPTY_SUB__", "主人正在整理菜单，稍后再来看看吧。" if not has_items else "")
        .replace("__MENU_DATA_JSON__", _safe_json_for_script(items))
    )
    return HTMLResponse(
        content=rendered,
        status_code=200,
        headers=_HTML_SECURITY_HEADERS,
    )


@public_router.get("/{token}/covers/{recipe_id}")
async def get_shared_recipe_cover(
    token: str,
    recipe_id: UUID,
    request: Request,
    session: SessionDep,
) -> Response:
    """Serve a cover image scoped strictly to an active family share token."""
    if not _share_cover_limiter.check(client_ip(request)):
        return Response(status_code=429, headers=_MEDIA_SECURITY_HEADERS)

    share = await get_active_share_by_token(session, token)
    if share is None:
        return Response(status_code=404, headers=_MEDIA_SECURITY_HEADERS)

    row = await session.get(Recipe, recipe_id)
    if (
        row is None
        or row.family_id != share.family_id
        or row.cover_storage_key is None
    ):
        return Response(status_code=404, headers=_MEDIA_SECURITY_HEADERS)

    return await serve_recipe_cover(
        row,
        presign_ttl_seconds=600,
        extra_headers=_MEDIA_SECURITY_HEADERS,
    )


@public_router.post(
    "/{token}/orders",
    response_model=ApiResponse[RecipeOrderPublicReceipt],
    status_code=201,
)
async def submit_shared_menu_order(
    token: str,
    payload: RecipeOrderPublicCreate,
    request: Request,
    response: Response,
    session: SessionDep,
) -> ApiResponse[RecipeOrderPublicReceipt]:
    """Submit a dish order from an active shared H5 menu link."""
    response.headers.update(_MEDIA_SECURITY_HEADERS)
    response.headers["Cache-Control"] = "no-store"

    ip = client_ip(request)
    if not _share_order_token_limiter.check(
        f"{ip}:{token}"
    ) or not _share_order_ip_limiter.check(ip):
        raise AppError(
            ErrorCode.RATE_LIMIT,
            "点餐提交过于频繁，请稍后再试",
            status_code=429,
        )

    share = await get_active_share_by_token(session, token)
    if share is None:
        raise AppError(
            ErrorCode.NOT_FOUND,
            "菜单分享已关闭，无法提交点餐",
            status_code=404,
        )

    order = await create_public_order(session, share, payload)
    return ok(build_public_order_receipt(order))
