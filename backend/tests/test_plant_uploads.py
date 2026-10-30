"""植物逐张上传、原子提交、多图顺序和个人暂存权限。"""

import asyncio
import io
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from PIL import Image
from sqlalchemy import delete
from sqlmodel import select

from app.core.config import settings
from app.core.database import async_session_maker
from app.core.errors import AppError, ErrorCode
from app.models.family import Family
from app.models.membership import Membership
from app.models.plant_upload import PlantUploadBatch
from app.plugins.plant import routes, uploads
from app.plugins.plant.models import Plant, PlantLog
from app.services.family_storage import family_storage_keys


def photo(color):
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), color).save(buf, format="PNG")
    return buf.getvalue()


class Storage:
    def __init__(self):
        self.data = {}
        self.fail = False

    async def put(self, key, content, content_type):
        if self.fail:
            raise AppError(
                ErrorCode.VALIDATION_ERROR, "synthetic upload rejection", status_code=503
            )
        self.data[key] = (content, content_type)

    async def get(self, key):
        return self.data[key][0]

    async def delete(self, key):
        self.data.pop(key, None)


@pytest.fixture
async def case(client, authenticated_account_factory, monkeypatch):
    uid, token = await authenticated_account_factory()
    headers = {"Authorization": "Bearer " + token}
    fid = (
        await client.post("/api/v1/families", headers=headers, json={"name": "植物多图测试"})
    ).json()["data"]["id"]
    base = f"/api/v1/families/{fid}/plugins/plant"
    plant = (
        await client.post(base + "/plants", headers=headers, json={"name": "验收绿萝"})
    ).json()["data"]
    store = Storage()
    calls = []

    async def analyze(log_id):
        calls.append(log_id)

    monkeypatch.setattr(uploads, "storage", store)
    monkeypatch.setattr(routes, "storage", store)
    monkeypatch.setattr(uploads, "analyze_log", analyze)
    result = {
        "client": client,
        "headers": headers,
        "uid": uid,
        "fid": fid,
        "pid": plant["id"],
        "base": base,
        "url": base + "/plants/" + plant["id"] + "/uploads",
        "store": store,
        "calls": calls,
    }
    try:
        yield result
    finally:
        async with async_session_maker() as s:
            await s.execute(delete(Family).where(Family.id == fid))
            await s.commit()


async def create(c, count=2, **extra):
    payload = {"request_id": str(uuid4()), "count": count, "note": "多角度养护验收", **extra}
    r = await c["client"].post(c["url"], headers=c["headers"], json=payload)
    assert r.status_code == 200, r.text
    return r.json()["data"], payload


async def put(c, b, index, color="green", **kw):
    return await c["client"].post(
        c["url"] + "/" + b["id"] + "/photos/" + str(index),
        headers=kw.get("headers", c["headers"]),
        files={"file": ("photo.png", photo(color), "image/png")},
    )


async def finish(c, b):
    return await c["client"].post(c["url"] + "/" + b["id"] + "/finalize", headers=c["headers"])


async def test_partial_upload_is_hidden_and_full_commit_analyzes_one_ordered_log(case):
    c = case
    b, _ = await create(c)
    assert (await put(c, b, 1, "red")).status_code == 200
    assert c["calls"] == []
    assert (await finish(c, b)).status_code == 409
    logs = await c["client"].get(c["base"] + "/plants/" + c["pid"] + "/logs", headers=c["headers"])
    assert logs.json()["data"] == []
    async with async_session_maker() as s:
        assert (await s.get(Plant, UUID(c["pid"]))).cover_storage_key is None
    assert (await put(c, b, 0, "green")).status_code == 200
    r = await finish(c, b)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["status"] == "finalized"
    assert len(data["log"]["photo_urls"]) == 2
    assert c["calls"] == [UUID(b["id"])]
    async with async_session_maker() as s:
        logs = (
            (await s.execute(select(PlantLog).where(PlantLog.family_id == c["fid"])))
            .scalars()
            .all()
        )
        assert len(logs) == 1
        assert c["store"].data[logs[0].photos[0]["key"]][0] == photo("green")
        assert c["store"].data[logs[0].photos[1]["key"]][0] == photo("red")


async def test_six_photos_commit_and_duplicate_init_slot_finalize_are_idempotent(case):
    c = case
    b, payload = await create(c, 6)
    assert (await c["client"].post(c["url"], headers=c["headers"], json=payload)).json()["data"][
        "id"
    ] == b["id"]
    for i in range(6):
        assert (await put(c, b, i)).status_code == 200
    assert (await put(c, b, 0)).status_code == 200
    assert (await put(c, b, 0, "red")).status_code == 409
    a = await finish(c, b)
    d = await finish(c, b)
    assert a.json()["data"]["log"]["id"] == d.json()["data"]["log"]["id"]
    assert len(c["calls"]) == 1 and len(c["store"].data) == 6


async def test_concurrent_finalize_commits_and_analyzes_once(case):
    c = case
    b, _ = await create(c, 1)
    await put(c, b, 0)
    a, d = await asyncio.gather(finish(c, b), finish(c, b))
    assert a.status_code == d.status_code == 200
    assert a.json()["data"]["log"]["id"] == d.json()["data"]["log"]["id"]
    assert len(c["calls"]) == 1


async def test_upload_rejection_keeps_previous_slots_and_can_resume(case):
    c = case
    b, _ = await create(c)
    await put(c, b, 0)
    c["store"].fail = True
    assert (await put(c, b, 1)).status_code == 503
    status = (await c["client"].get(c["url"] + "/" + b["id"], headers=c["headers"])).json()["data"]
    assert status["uploaded_indices"] == [0]
    assert c["calls"] == []
    c["store"].fail = False
    await put(c, b, 1)
    assert (await finish(c, b)).status_code == 200
    assert len(c["calls"]) == 1


async def test_personal_receipt_and_other_family_cannot_be_borrowed(
    case, authenticated_account_factory
):
    c = case
    b, payload = await create(c)
    uid, token = await authenticated_account_factory()
    headers = {"Authorization": "Bearer " + token}
    async with async_session_maker() as s:
        s.add(
            Membership(user_id=uid, family_id=c["fid"], display_name="另一成员", avatar_emoji="🐱")
        )
        await s.commit()
    assert (await put(c, b, 0, headers=headers)).status_code == 404
    assert (await c["client"].post(c["url"], headers=headers, json=payload)).status_code == 404
    assert (
        await c["client"].get(
            c["url"].replace(c["fid"], str(uuid4())) + "/" + b["id"], headers=c["headers"]
        )
    ).status_code == 404
    assert c["store"].data == {}


@pytest.mark.parametrize("count", [0, 7])
async def test_invalid_photo_count_rejected(case, count):
    r = await case["client"].post(
        case["url"], headers=case["headers"], json={"request_id": str(uuid4()), "count": count}
    )
    assert r.status_code == 422


async def test_invalid_index_image_size_and_changed_receipt_rejected(case, monkeypatch):
    c = case
    b, payload = await create(c)
    assert (await put(c, b, 2)).status_code == 400
    r = await c["client"].post(
        c["url"] + "/" + b["id"] + "/photos/0",
        headers=c["headers"],
        files={"file": ("bad.png", b"not an image", "image/png")},
    )
    assert r.status_code >= 400
    assert (
        await c["client"].post(c["url"], headers=c["headers"], json={**payload, "count": 1})
    ).status_code == 409
    monkeypatch.setattr(settings, "max_upload_bytes", 1)
    assert (await put(c, b, 0)).status_code == 413
    assert c["store"].data == {}


async def test_expired_partial_upload_is_cleaned_but_finalized_photos_survive(case):
    c = case
    b, _ = await create(c)
    await put(c, b, 0)
    async with async_session_maker() as s:
        row = await s.get(PlantUploadBatch, UUID(b["id"]))
        row.created_at = datetime.now(UTC) - timedelta(days=2)
        s.add(row)
        await s.commit()
    assert (
        await c["client"].get(c["url"] + "/" + b["id"], headers=c["headers"])
    ).status_code == 410
    async with async_session_maker() as s:
        assert await uploads.cleanup_expired_batches(s) == 1
    assert not c["store"].data
    done, _ = await create(c, 1)
    await put(c, done, 0)
    await finish(c, done)
    async with async_session_maker() as s:
        row = await s.get(PlantUploadBatch, UUID(done["id"]))
        row.created_at = datetime.now(UTC) - timedelta(days=2)
        s.add(row)
        await s.commit()
        assert await uploads.cleanup_expired_batches(s) == 0
    assert len(c["store"].data) == 1


async def test_deleted_final_log_cannot_be_recreated_by_old_receipt(case):
    c = case
    b, _ = await create(c, 1)
    await put(c, b, 0)
    await finish(c, b)
    assert (
        await c["client"].delete(
            c["base"] + "/plants/" + c["pid"] + "/logs/" + b["id"], headers=c["headers"]
        )
    ).status_code == 200
    assert (await finish(c, b)).status_code == 410
    assert c["store"].data == {}


async def test_family_storage_and_plant_delete_include_all_final_and_partial_photos(case):
    c = case
    b, _ = await create(c)
    await put(c, b, 0)
    await put(c, b, 1)
    await finish(c, b)
    draft, _ = await create(c, 1)
    await put(c, draft, 0)
    async with async_session_maker() as s:
        assert set(await family_storage_keys(s, UUID(c["fid"]))) == set(c["store"].data)
    assert len(c["store"].data) == 3
    r = await c["client"].delete(c["base"] + "/plants/" + c["pid"], headers=c["headers"])
    assert r.status_code == 200
    assert c["store"].data == {}
