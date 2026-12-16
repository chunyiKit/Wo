"""小程序逐张上传照片；全部成功后原子提交一条记录并统一分析。"""

import asyncio
import contextlib
import hashlib
import logging
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, File, UploadFile
from pydantic import BaseModel
from pydantic import Field as PydanticField
from sqlmodel import select

from app.api.deps import SessionDep
from app.core.auth import CurrentUserDep
from app.core.config import settings
from app.core.database import async_session_maker
from app.core.errors import AppError, ErrorCode
from app.core.images import validate_image
from app.core.permissions import require_membership
from app.core.response import ok
from app.core.storage import storage
from app.models.plant_upload import PlantUploadBatch
from app.plugins.plant.ai import analyze_log
from app.plugins.plant.models import MAX_LOG_PHOTOS, MAX_NOTE_LEN, Plant, PlantLog
from app.plugins.plant.service import build_log_read, build_storage_key

logger = logging.getLogger(__name__)
router = APIRouter(
    prefix="/families/{family_id}/plugins/plant/plants/{plant_id}/uploads", tags=["plant"]
)


class BatchCreate(BaseModel):
    request_id: UUID
    count: int = PydanticField(ge=1, le=MAX_LOG_PHOTOS)
    note: str | None = PydanticField(default=None, max_length=MAX_NOTE_LEN)


async def locked_plant(session, user, family_id, plant_id):
    await require_membership(session, user.id, family_id)
    plant = (
        await session.execute(
            select(Plant)
            .where(Plant.id == plant_id, Plant.family_id == family_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if plant is None:
        raise AppError(ErrorCode.NOT_FOUND, "植物不存在", status_code=404)
    return plant


async def batch_for(session, user, family_id, plant_id, batch_id):
    row = (
        await session.execute(
            select(PlantUploadBatch)
            .where(PlantUploadBatch.id == batch_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if (
        row is None
        or row.family_id != family_id
        or row.plant_id != plant_id
        or row.user_id != user.id
    ):
        raise AppError(ErrorCode.NOT_FOUND, "上传任务不存在", status_code=404)
    if row.finalized_at is None and row.created_at < datetime.now(UTC) - timedelta(days=1):
        raise AppError(
            ErrorCode.VALIDATION_ERROR, "上传任务已过期，请重新选择照片", status_code=410
        )
    return row


async def batch_read(session, row):
    log = await session.get(PlantLog, row.finalized_log_id) if row.finalized_log_id else None
    if row.finalized_at and log is None:
        raise AppError(ErrorCode.NOT_FOUND, "这条记录已删除，不能重复提交", status_code=410)
    return {
        "id": row.id,
        "status": "finalized" if row.finalized_at else "uploading",
        "uploaded_indices": sorted(int(i) for i in row.photos),
        "log": build_log_read(log) if log else None,
    }


@router.post("")
async def create_batch(
    family_id: UUID,
    plant_id: UUID,
    payload: BatchCreate,
    session: SessionDep,
    current_user: CurrentUserDep,
):
    await locked_plant(session, current_user, family_id, plant_id)
    existing = await session.get(PlantUploadBatch, payload.request_id)
    note = (payload.note or "").strip() or None
    if existing:
        row = await batch_for(session, current_user, family_id, plant_id, payload.request_id)
        if row.count != payload.count or row.note != note:
            raise AppError(
                ErrorCode.VALIDATION_ERROR, "上传内容已变化，请重新选择照片", status_code=409
            )
    else:
        row = PlantUploadBatch(
            id=payload.request_id,
            family_id=family_id,
            plant_id=plant_id,
            user_id=current_user.id,
            count=payload.count,
            note=note,
        )
        session.add(row)
        await session.commit()
    return ok(await batch_read(session, row))


@router.get("/{batch_id}")
async def get_batch(
    family_id: UUID,
    plant_id: UUID,
    batch_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
):
    await locked_plant(session, current_user, family_id, plant_id)
    return ok(
        await batch_read(
            session, await batch_for(session, current_user, family_id, plant_id, batch_id)
        )
    )


@router.post("/{batch_id}/photos/{index}")
async def upload_photo(
    family_id: UUID,
    plant_id: UUID,
    batch_id: UUID,
    index: int,
    session: SessionDep,
    current_user: CurrentUserDep,
    file: Annotated[UploadFile, File(...)],
):
    await locked_plant(session, current_user, family_id, plant_id)
    row = await batch_for(session, current_user, family_id, plant_id, batch_id)
    if not 0 <= index < row.count:
        raise AppError(ErrorCode.VALIDATION_ERROR, "照片序号超出范围", status_code=400)
    content = await file.read(settings.max_upload_bytes + 1)
    if len(content) > settings.max_upload_bytes:
        raise AppError(ErrorCode.FILE_TOO_LARGE, "照片不能超过 20 MB", status_code=413)
    content_type, ext, _, _ = validate_image(content)
    digest = hashlib.sha256(content).hexdigest()
    old = row.photos.get(str(index))
    if old:
        if old["sha256"] != digest:
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                "这张照片已上传，请返回核对后重新建记录",
                status_code=409,
            )
        return ok(await batch_read(session, row))
    if row.finalized_at:
        raise AppError(ErrorCode.VALIDATION_ERROR, "记录已提交，不能继续上传", status_code=409)
    key = build_storage_key(family_id, plant_id, row.id, ext, index=index)
    await storage.put(key, content, content_type)
    row.photos = {
        **row.photos,
        str(index): {"key": key, "content_type": content_type, "sha256": digest},
    }
    session.add(row)
    try:
        await session.commit()
    except Exception:
        with contextlib.suppress(Exception):
            await storage.delete(key)
        raise
    return ok(await batch_read(session, row))


@router.post("/{batch_id}/finalize")
async def finalize_batch(
    family_id: UUID,
    plant_id: UUID,
    batch_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
    background: BackgroundTasks,
):
    plant = await locked_plant(session, current_user, family_id, plant_id)
    row = await batch_for(session, current_user, family_id, plant_id, batch_id)
    if row.finalized_at:
        return ok(await batch_read(session, row))
    if sorted(int(i) for i in row.photos) != list(range(row.count)):
        raise AppError(
            ErrorCode.VALIDATION_ERROR, "照片尚未全部上传，请继续上传后提交", status_code=409
        )
    photos = [
        {"key": row.photos[str(i)]["key"], "content_type": row.photos[str(i)]["content_type"]}
        for i in range(row.count)
    ]
    first = photos[0]
    log = PlantLog(
        id=row.id,
        family_id=family_id,
        plant_id=plant_id,
        photos=photos,
        photo_storage_key=first["key"],
        photo_content_type=first["content_type"],
        photo_version=1,
        note=row.note,
        ai_status="pending",
    )
    session.add(log)
    await session.flush()
    if not plant.cover_storage_key:
        plant.cover_storage_key, plant.cover_content_type = first["key"], first["content_type"]
        plant.cover_version += 1
        session.add(plant)
    row.finalized_log_id, row.finalized_at = log.id, datetime.now(UTC)
    session.add(row)
    await session.commit()
    background.add_task(analyze_log, log.id)
    return ok(await batch_read(session, row))


async def cleanup_expired_batches(session, *, now=None):
    now = now or datetime.now(UTC)
    rows = (
        (
            await session.execute(
                select(PlantUploadBatch)
                .where(
                    PlantUploadBatch.finalized_at.is_(None),
                    PlantUploadBatch.created_at < now - timedelta(days=1),
                )
                .limit(100)
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )
    count = 0
    for row in rows:
        try:
            for photo in row.photos.values():
                await storage.delete(photo["key"])
        except Exception:
            logger.warning("plant upload %s cleanup will retry", row.id)
            continue
        await session.delete(row)
        count += 1
    await session.commit()
    return count


async def run_upload_cleanup(stop):
    while not stop.is_set():
        try:
            async with async_session_maker() as session:
                await cleanup_expired_batches(session)
        except Exception:
            logger.exception("plant upload cleanup failed")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=3600)
