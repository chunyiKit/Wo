"""Recipe business logic — author display injection, sharing + home preview hook."""

from datetime import UTC, datetime
import re
import secrets
from uuid import UUID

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
    Recipe,
    RecipeFamilyShare,
    RecipeRead,
    RecipeShareRead,
    RecipeTag,
)
from app.plugins.registry import PluginPreview
from app.services.membership import MemberInfo, author_avatar_url, historical_member_info

# 12 random bytes → 16 URL-safe chars (96 bits of entropy, unguessable yet compact for QR codes).
_SHARE_TOKEN_BYTES = 12
_SHARE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{8,32}$")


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
