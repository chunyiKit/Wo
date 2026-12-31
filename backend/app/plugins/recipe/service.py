"""Recipe business logic — author display injection, sharing + home preview hook."""

import re
import secrets
from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select
from starlette.responses import RedirectResponse, Response

from app.core.config import settings
from app.core.errors import AppError, ErrorCode
from app.core.storage import PresignableStorage, storage
from app.models.plugin import InstalledPlugin
from app.plugins.recipe.models import (
    DEFAULT_TAGS,
    MAX_ORDER_ITEM_QTY,
    MAX_ORDER_ITEMS,
    Recipe,
    RecipeFamilyShare,
    RecipeOrder,
    RecipeOrderItemRead,
    RecipeOrderPublicCreate,
    RecipeOrderPublicItemRead,
    RecipeOrderPublicReceipt,
    RecipeOrderRead,
    RecipeRead,
    RecipeShareRead,
    RecipeTag,
)
from app.plugins.registry import PluginPreview
from app.services import notification as notification_service
from app.services.membership import MemberInfo, author_avatar_url, historical_member_info

# 12 random bytes → 16 URL-safe chars (96 bits of entropy, unguessable yet compact for QR codes).
_SHARE_TOKEN_BYTES = 12
_SHARE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{8,32}$")
_SHANGHAI = ZoneInfo("Asia/Shanghai")
_DEFAULT_ORDER_LIMIT = 50
_MAX_ORDER_LIMIT = 100


def build_cover_storage_key(family_id: UUID, recipe_id: UUID, ext: str) -> str:
    """Namespace recipe covers by family for easy backup/cleanup boundaries."""
    return f"recipes/{family_id}/{recipe_id}.{ext}"


def build_cover_url(family_id: UUID, recipe_id: UUID, version: int) -> str:
    """Relative raw-bytes URL with a `?v=` cache-buster keyed on the version."""
    return (
        f"/api/v1/families/{family_id}/plugins/recipe/recipes/{recipe_id}"
        f"/cover?v={version}"
    )


def build_read(row: Recipe, members: dict[UUID, MemberInfo]) -> RecipeRead:
    """Serialize a row, injecting author display info + cover URL (immutable copy)."""
    read = RecipeRead.model_validate(row, from_attributes=True)
    info = historical_member_info(members, row.created_by)
    cover_url = (
        build_cover_url(row.family_id, row.id, row.cover_version)
        if row.cover_storage_key is not None
        else None
    )
    return read.model_copy(
        update={
            "creator_name": info.name if info else None,
            "creator_emoji": info.emoji if info else None,
            "creator_avatar_url": author_avatar_url(
                row.family_id, row.created_by, info
            ),
            "cover_url": cover_url,
        }
    )


async def _query_tags(session: AsyncSession, family_id: UUID) -> list[str]:
    """Raw tag names, oldest first. No seeding."""
    stmt = (
        select(RecipeTag)
        .where(RecipeTag.family_id == family_id)
        .order_by(RecipeTag.created_at)
    )
    return [r.name for r in (await session.execute(stmt)).scalars().all()]


async def _mark_seeded(session: AsyncSession, family_id: UUID) -> None:
    """Flag the recipe install so we never re-seed (deleting all stays empty).

    Stored on InstalledPlugin.config rather than a new column — recipe is
    single-instance, so there's exactly one row per family. If the plugin isn't
    installed (tags hit without a card) there's nowhere to mark; we skip.
    """
    ip = (
        await session.execute(
            select(InstalledPlugin).where(
                InstalledPlugin.family_id == family_id,
                InstalledPlugin.plugin_id == "recipe",
            )
        )
    ).scalars().first()
    if ip is not None and not ip.config.get("tags_seeded"):
        # Reassign (not mutate-in-place) so SQLAlchemy detects the JSONB change.
        ip.config = {**ip.config, "tags_seeded": True}
        session.add(ip)
        await session.commit()


async def list_tags(session: AsyncSession, family_id: UUID) -> list[str]:
    """Family's tag palette, oldest first.

    The first time a family reads an empty list we seed the recommended starter
    tags (and mark it seeded). After that the list is fully user-managed —
    deleting down to empty stays empty.
    """
    rows = await _query_tags(session, family_id)
    if rows:
        return rows

    ip = (
        await session.execute(
            select(InstalledPlugin).where(
                InstalledPlugin.family_id == family_id,
                InstalledPlugin.plugin_id == "recipe",
            )
        )
    ).scalars().first()
    if ip is not None and ip.config.get("tags_seeded"):
        return []  # Emptied on purpose — respect it.

    session.add_all(
        [RecipeTag(family_id=family_id, name=name) for name in DEFAULT_TAGS]
    )
    await session.commit()
    await _mark_seeded(session, family_id)
    return list(DEFAULT_TAGS)


async def add_tag(session: AsyncSession, family_id: UUID, name: str) -> list[str]:
    """Add a tag (idempotent, trimmed). Returns the updated list."""
    name = name.strip()
    if name:
        existing = (
            await session.execute(
                select(RecipeTag).where(
                    RecipeTag.family_id == family_id, RecipeTag.name == name
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            session.add(RecipeTag(family_id=family_id, name=name))
            await session.commit()
    # Adding counts as curating the list → don't let a later empty re-seed.
    await _mark_seeded(session, family_id)
    return await _query_tags(session, family_id)


async def delete_tag(session: AsyncSession, family_id: UUID, name: str) -> list[str]:
    """Remove a tag from the palette. Existing recipes keep their category."""
    row = (
        await session.execute(
            select(RecipeTag).where(
                RecipeTag.family_id == family_id, RecipeTag.name == name
            )
        )
    ).scalar_one_or_none()
    if row is not None:
        await session.delete(row)
        await session.commit()
    await _mark_seeded(session, family_id)  # deleting down to empty must stick
    return await _query_tags(session, family_id)


async def preview_hook(
    session: AsyncSession, ip: InstalledPlugin, _viewer_id: UUID | None = None
) -> PluginPreview:
    """Render the home card: newest dish name + total count."""
    stmt = (
        select(Recipe)
        .where(Recipe.family_id == ip.family_id)
        .order_by(Recipe.created_at.desc())
    )
    rows = list((await session.execute(stmt)).scalars().all())

    if not rows:
        return PluginPreview(
            primary="还没有菜谱",
            secondary="点击添加第一道菜",
            color_token="accent",
            emoji="🍳",
        )

    latest = rows[0]
    return PluginPreview(
        primary=latest.name,
        secondary=f"共 {len(rows)} 道菜",
        color_token="accent",
        emoji=latest.emoji,
    )


# ---- Family menu H5 sharing ----------------------------------------------


def build_share_url(token: str) -> str:
    """Build the full public H5 menu URL from `SHARE_BASE_URL` (or `WEB_BASE_URL`)."""
    base = (settings.share_base_url or settings.web_base_url).rstrip("/")
    return f"{base}/s/recipe/{token}"


def build_share_read(share: RecipeFamilyShare | None) -> RecipeShareRead:
    if share is None or share.revoked_at is not None:
        return RecipeShareRead(enabled=False)
    return RecipeShareRead(
        enabled=True,
        token=share.token,
        share_url=build_share_url(share.token),
        created_at=share.created_at,
    )


async def get_active_share(
    session: AsyncSession, family_id: UUID
) -> RecipeFamilyShare | None:
    stmt = (
        select(RecipeFamilyShare)
        .where(
            RecipeFamilyShare.family_id == family_id,
            RecipeFamilyShare.revoked_at.is_(None),
        )
        .order_by(RecipeFamilyShare.created_at.desc())
    )
    return (await session.execute(stmt)).scalars().first()


async def get_active_share_by_token(
    session: AsyncSession, token: str
) -> RecipeFamilyShare | None:
    if not _SHARE_TOKEN_RE.match(token):
        return None
    stmt = select(RecipeFamilyShare).where(
        RecipeFamilyShare.token == token,
        RecipeFamilyShare.revoked_at.is_(None),
    )
    return (await session.execute(stmt)).scalars().first()


async def enable_share(
    session: AsyncSession, family_id: UUID, user_id: UUID
) -> RecipeFamilyShare:
    """Idempotently enable family menu sharing (reuses active token if already on)."""
    existing = await get_active_share(session, family_id)
    if existing is not None:
        return existing

    for _ in range(5):
        row = RecipeFamilyShare(
            family_id=family_id,
            token=secrets.token_urlsafe(_SHARE_TOKEN_BYTES),
            created_by=user_id,
        )
        session.add(row)
        try:
            await session.commit()
            await session.refresh(row)
            return row
        except IntegrityError:
            await session.rollback()
            # Either a concurrent enable won the partial unique index, or the
            # token collided; re-check active share before retrying.
            winner = await get_active_share(session, family_id)
            if winner is not None:
                return winner

    raise AppError(ErrorCode.INTERNAL, "无法生成分享链接，请重试", status_code=500)


async def disable_share(session: AsyncSession, family_id: UUID) -> None:
    """Revoke the active share link so previously issued QR codes stop working immediately."""
    stmt = select(RecipeFamilyShare).where(
        RecipeFamilyShare.family_id == family_id,
        RecipeFamilyShare.revoked_at.is_(None),
    )
    rows = (await session.execute(stmt)).scalars().all()
    if not rows:
        return
    now = datetime.now(UTC)
    for row in rows:
        row.revoked_at = now
        session.add(row)
    await session.commit()


async def serve_recipe_cover(
    row: Recipe,
    *,
    presign_ttl_seconds: int = 3600,
    extra_headers: dict[str, str] | None = None,
) -> Response:
    """Serve a recipe's cover image, offloading to COS presigned URLs when configured."""
    if row.cover_storage_key is None:
        raise AppError(ErrorCode.NOT_FOUND, "该菜谱没有封面照片", status_code=404)
    if isinstance(storage, PresignableStorage):
        url = await storage.presigned_get_url(
            row.cover_storage_key, ttl_seconds=presign_ttl_seconds
        )
        headers = {"Cache-Control": "no-store"}
        if extra_headers:
            headers.update(extra_headers)
        return RedirectResponse(url, status_code=302, headers=headers)
    try:
        data = await storage.get(row.cover_storage_key)
    except FileNotFoundError as exc:
        raise AppError(ErrorCode.INTERNAL, "封面文件丢失", status_code=500) from exc
    headers = {"Cache-Control": "public, max-age=31536000, immutable"}
    if extra_headers:
        headers.update(extra_headers)
    return Response(
        content=data,
        media_type=row.cover_content_type or "application/octet-stream",
        headers=headers,
    )


# ---- Shared menu dish ordering -------------------------------------------


def format_order_time(dt: datetime) -> str:
    """Format an order timestamp in Beijing time (`YYYY-MM-DD HH:MM`)."""
    aware = dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    return aware.astimezone(_SHANGHAI).strftime("%Y-%m-%d %H:%M")


def _truncate(text: str, max_len: int) -> str:
    if len(text) <= max_len:
        return text
    return text[: max_len - 1] + "…"


def _order_notification_copy(order: RecipeOrder) -> tuple[str, str]:
    items = order.items or []
    dish_count = len(items)
    total_qty = sum(max(1, int(i.get("quantity", 1))) for i in items)
    count_part = (
        f"共 {dish_count} 道菜"
        if total_qty == dish_count
        else f"{dish_count} 道菜 · 共 {total_qty} 份"
    )
    if order.diner_name:
        title = f"{order.diner_name}点菜啦（{count_part}）"
    else:
        title = f"收到新的点餐（{count_part}）"

    dish_parts = [
        f"{i.get('name', '')}×{int(i.get('quantity', 1))}"
        if int(i.get("quantity", 1)) > 1
        else str(i.get("name", ""))
        for i in items
    ]
    body = "、".join(p for p in dish_parts if p)
    if order.note:
        body = f"{body} · 备注：{order.note}" if body else f"备注：{order.note}"
    return _truncate(title, 100), _truncate(body, 280)


def build_public_order_receipt(order: RecipeOrder) -> RecipeOrderPublicReceipt:
    """Build a privacy-safe receipt for the H5 guest (no family_id or internal IDs)."""
    items = [
        RecipeOrderPublicItemRead(
            name=str(raw.get("name", "")),
            emoji=str(raw.get("emoji") or "🍳"),
            category=str(raw.get("category") or ""),
            quantity=max(1, int(raw.get("quantity", 1))),
        )
        for raw in (order.items or [])
        if isinstance(raw, dict)
    ]
    return RecipeOrderPublicReceipt(
        id=order.id,
        diner_name=order.diner_name,
        note=order.note,
        items=items,
        dish_count=len(items),
        total_quantity=sum(i.quantity for i in items),
        created_at=order.created_at,
        ordered_at_label=format_order_time(order.created_at),
    )


async def create_public_order(
    session: AsyncSession,
    share: RecipeFamilyShare,
    payload: RecipeOrderPublicCreate,
) -> RecipeOrder:
    """Validate and persist a dish order from an active share link, then notify family."""
    merged: dict[UUID, int] = {}
    for entry in payload.items:
        new_qty = merged.get(entry.recipe_id, 0) + entry.quantity
        if new_qty > MAX_ORDER_ITEM_QTY:
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                f"单道菜最多点 {MAX_ORDER_ITEM_QTY} 份",
                status_code=400,
            )
        merged[entry.recipe_id] = new_qty

    if not merged or len(merged) > MAX_ORDER_ITEMS:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "请至少选择一道菜品",
            status_code=400,
        )

    stmt = select(Recipe).where(
        Recipe.family_id == share.family_id,
        Recipe.id.in_(list(merged.keys())),
    )
    recipes_by_id = {
        row.id: row for row in (await session.execute(stmt)).scalars().all()
    }
    if len(recipes_by_id) != len(merged):
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "所选菜品不存在或已变更，请刷新菜单后重试",
            status_code=400,
        )

    diner_name = (payload.diner_name or "").strip() or None
    note = (payload.note or "").strip() or None
    snapshot_items = [
        {
            "recipe_id": str(recipe.id),
            "name": recipe.name,
            "emoji": recipe.emoji or "🍳",
            "category": recipe.category or "",
            "quantity": qty,
        }
        for rid, qty in merged.items()
        for recipe in (recipes_by_id[rid],)
    ]

    order = RecipeOrder(
        family_id=share.family_id,
        share_id=share.id,
        diner_name=diner_name,
        note=note,
        items=snapshot_items,
    )
    session.add(order)

    title, body = _order_notification_copy(order)
    await notification_service.notify_family(
        session,
        family_id=share.family_id,
        notification_type="recipe_order_created",
        title=title,
        body=body,
        icon_emoji="🛎️",
        deeplink=f"wo://family/{share.family_id}/plugins/recipe?order={order.id}",
    )

    await session.commit()
    await session.refresh(order)
    return order


async def _build_order_reads(
    session: AsyncSession,
    family_id: UUID,
    orders: Sequence[RecipeOrder],
) -> list[RecipeOrderRead]:
    """Hydrate orders with live recipe existence + cover URL in one batch query."""
    if not orders:
        return []

    recipe_ids: set[UUID] = set()
    for order in orders:
        for raw in order.items or []:
            if not isinstance(raw, dict):
                continue
            raw_id = raw.get("recipe_id")
            if raw_id:
                try:
                    recipe_ids.add(UUID(str(raw_id)))
                except ValueError:
                    continue

    recipes_by_id: dict[UUID, Recipe] = {}
    if recipe_ids:
        stmt = select(Recipe).where(
            Recipe.family_id == family_id,
            Recipe.id.in_(list(recipe_ids)),
        )
        recipes_by_id = {
            row.id: row for row in (await session.execute(stmt)).scalars().all()
        }

    result: list[RecipeOrderRead] = []
    for order in orders:
        items: list[RecipeOrderItemRead] = []
        for raw in order.items or []:
            if not isinstance(raw, dict):
                continue
            try:
                rid = UUID(str(raw.get("recipe_id")))
            except ValueError:
                continue
            live = recipes_by_id.get(rid)
            cover_url = (
                build_cover_url(live.family_id, live.id, live.cover_version)
                if live is not None and live.cover_storage_key is not None
                else None
            )
            items.append(
                RecipeOrderItemRead(
                    recipe_id=rid,
                    name=str(raw.get("name", "")),
                    emoji=str(raw.get("emoji") or "🍳"),
                    category=str(raw.get("category") or ""),
                    quantity=max(1, int(raw.get("quantity", 1))),
                    cover_url=cover_url,
                    recipe_exists=live is not None,
                )
            )
        result.append(
            RecipeOrderRead(
                id=order.id,
                family_id=order.family_id,
                diner_name=order.diner_name,
                note=order.note,
                items=items,
                dish_count=len(items),
                total_quantity=sum(i.quantity for i in items),
                created_at=order.created_at,
            )
        )
    return result


async def list_orders(
    session: AsyncSession,
    family_id: UUID,
    *,
    limit: int = _DEFAULT_ORDER_LIMIT,
) -> list[RecipeOrderRead]:
    """List a family's submitted dish orders, newest first."""
    limit = max(1, min(limit, _MAX_ORDER_LIMIT))
    stmt = (
        select(RecipeOrder)
        .where(RecipeOrder.family_id == family_id)
        .order_by(RecipeOrder.created_at.desc(), RecipeOrder.id.desc())
        .limit(limit)
    )
    rows = list((await session.execute(stmt)).scalars().all())
    return await _build_order_reads(session, family_id, rows)


async def get_order(
    session: AsyncSession,
    family_id: UUID,
    order_id: UUID,
) -> RecipeOrderRead:
    """Fetch a single order belonging to `family_id`, or raise 404."""
    row = await session.get(RecipeOrder, order_id)
    if row is None or row.family_id != family_id:
        raise AppError(ErrorCode.NOT_FOUND, "点餐记录不存在", status_code=404)
    return (await _build_order_reads(session, family_id, [row]))[0]


async def delete_order(
    session: AsyncSession,
    family_id: UUID,
    order_id: UUID,
) -> None:
    """Delete an order belonging to `family_id`, or raise 404."""
    row = await session.get(RecipeOrder, order_id)
    if row is None or row.family_id != family_id:
        raise AppError(ErrorCode.NOT_FOUND, "点餐记录不存在", status_code=404)
    await session.delete(row)
    await session.commit()
