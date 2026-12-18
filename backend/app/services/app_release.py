"""Android in-app update — the single "latest release" manifest + APK blob.

We keep exactly one published release at a time. The APK blob lives in one of
two places, decided at publish time by whether COS is configured:

- **COS 模式**（生产）：APK 私有上传，manifest 仅记录对象地址；下载时
  动态签名并跳转 COS，文件传输不经过 CVM。
- **Local mode** (dev/tests): APK is written to disk under
  `STORAGE_ROOT/app-release/`, and served via `/api/v1/app/download`. Same
  behaviour as before COS was introduced.

The manifest sidecar (`manifest.json`) always lives on disk, and is the source
of truth for "what version is published, and where to fetch it". Publishing a
new build overwrites the previous one.

The APK is written to a temp file first (streaming, hashed mid-flight) so a
half-uploaded build can never be served, and so we never hold a 100 MB APK in
memory.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.core.config import settings
from app.core.cos import get_cos_client, normalised_apk_key
from app.core.errors import AppError, ErrorCode

_RELEASE_DIRNAME = "app-release"
_APK_FILENAME = "wo-release.apk"
_MANIFEST_FILENAME = "manifest.json"
_DOWNLOAD_URL_TTL_SECONDS = 3600

# Uploaded to COS as octet-stream on purpose: Tencent Cloud's
# DownloadForbidden filter on the default `*.myqcloud.com` domain triggers on
# the official APK MIME (`application/vnd.android.package-archive`). The App
# downloader writes bytes to a local `*.apk` path and invokes the installer
# with an explicit type, so the remote Content-Type is irrelevant for install.
_APK_CONTENT_TYPE = "application/octet-stream"

# Storage marker in the manifest. "local" is the legacy default — manifests
# written before COS was introduced have no marker and resolve to "local".
_STORAGE_LOCAL = "local"
_STORAGE_COS = "cos"


@dataclass(frozen=True)
class ReleaseManifest:
    """Metadata for the one published release. Mirrors `manifest.json`."""

    version_name: str
    version_code: int
    notes: str
    size: int
    sha256: str
    published_at: str
    # "local" → blob is on disk, served by /app/download.
    # "cos" → 文件在 COS，下载时签名 cos_url。
    storage: str = _STORAGE_LOCAL
    # 持久化对象地址（不含签名），兼容旧版公开链接；本地模式为空。
    cos_url: str = ""

    def to_dict(self) -> dict:
        return {
            "version_name": self.version_name,
            "version_code": self.version_code,
            "notes": self.notes,
            "size": self.size,
            "sha256": self.sha256,
            "published_at": self.published_at,
            "storage": self.storage,
            "cos_url": self.cos_url,
        }


def _release_dir() -> Path:
    return Path(settings.storage_root).resolve() / _RELEASE_DIRNAME


def _apk_path() -> Path:
    return _release_dir() / _APK_FILENAME


def _manifest_path() -> Path:
    return _release_dir() / _MANIFEST_FILENAME


def get_manifest() -> ReleaseManifest | None:
    """Return the published release's metadata, or None if nothing is published.

    For local-mode releases we also verify the APK file still exists on disk;
    a missing blob means "no release". For COS-mode releases we trust the
    manifest — we can't cheaply verify the remote object exists on every
    /version call, and a transient COS outage shouldn't make the client think
    the release was unpublished.
    """
    mp = _manifest_path()
    if not mp.exists():
        return None
    try:
        raw = json.loads(mp.read_text(encoding="utf-8"))
        storage = str(raw.get("storage") or _STORAGE_LOCAL)
        if storage == _STORAGE_LOCAL and not _apk_path().exists():
            return None
        return ReleaseManifest(
            version_name=str(raw["version_name"]),
            version_code=int(raw["version_code"]),
            notes=str(raw.get("notes", "")),
            size=int(raw["size"]),
            sha256=str(raw["sha256"]),
            published_at=str(raw["published_at"]),
            storage=storage,
            cos_url=str(raw.get("cos_url", "")),
        )
    except (ValueError, KeyError, OSError):
        # A corrupt manifest is treated as "no release" rather than crashing
        # the version check — the client just sees "already up to date".
        return None


def apk_path_for_download() -> Path | None:
    """Path to the published APK for streaming, or None if absent / on COS.

    /app/download uses this to decide between streaming locally and falling
    back to a redirect. COS-mode releases always return None here.
    """
    manifest = get_manifest()
    if manifest is None or manifest.storage != _STORAGE_LOCAL:
        return None
    path = _apk_path()
    return path if path.exists() else None


def presigned_download_url(manifest: ReleaseManifest) -> str:
    """每次下载重新签名，配置缺失或不匹配时不回退到无签名链接。"""
    cos = get_cos_client()
    if cos is None:
        raise AppError(ErrorCode.INTERNAL, "更新下载暂不可用", status_code=503)
    try:
        return cos.presigned_get_url(manifest.cos_url, ttl_seconds=_DOWNLOAD_URL_TTL_SECONDS)
    except ValueError as exc:
        raise AppError(ErrorCode.INTERNAL, "更新下载暂不可用", status_code=503) from exc


async def publish(
    stream: AsyncIterator[bytes],
    *,
    version_name: str,
    version_code: int,
    notes: str,
    max_bytes: int,
) -> ReleaseManifest:
    """Write a new release from an upload stream, replacing any previous one.

    Streams to a temp file while hashing and counting bytes, enforces the size
    cap mid-stream, then either:

    - 配置 COS 时私有上传，并在 manifest 中记录不含签名的对象地址，或
    - atomically swaps it in as the local APK blob.

    Raises ValueError if the upload exceeds `max_bytes` or is empty.
    """
    release_dir = _release_dir()
    release_dir.mkdir(parents=True, exist_ok=True)

    tmp = release_dir / f".{_APK_FILENAME}.uploading"
    hasher = hashlib.sha256()
    size = 0
    try:
        with tmp.open("wb") as fh:
            async for chunk in stream:
                if not chunk:
                    continue
                size += len(chunk)
                if size > max_bytes:
                    raise ValueError("apk exceeds size limit")
                hasher.update(chunk)
                fh.write(chunk)
        if size == 0:
            raise ValueError("empty upload")

        cos = get_cos_client()
        if cos is not None:
            # COS mode: upload temp file → record URL → discard temp.
            key = normalised_apk_key(version_code)
            cos.put_object(key, tmp, _APK_CONTENT_TYPE)
            cos_url = cos.object_url(key)
            tmp.unlink(missing_ok=True)
            # Clean up any stale local APK from a previous local-mode publish
            # so /download doesn't accidentally serve an outdated build.
            _apk_path().unlink(missing_ok=True)
            storage = _STORAGE_COS
        else:
            # Local mode: atomic swap into place.
            os.replace(tmp, _apk_path())
            cos_url = ""
            storage = _STORAGE_LOCAL
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise

    manifest = ReleaseManifest(
        version_name=version_name,
        version_code=version_code,
        notes=notes,
        size=size,
        sha256=hasher.hexdigest(),
        published_at=datetime.now(UTC).isoformat(),
        storage=storage,
        cos_url=cos_url,
    )
    _manifest_path().write_text(
        json.dumps(manifest.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return manifest
