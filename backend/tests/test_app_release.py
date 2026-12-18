import json
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.core.cos import CosConfig, _CosSdkClient


@pytest.fixture
async def client():
    # 发布接口只访问文件系统和 COS，无需启动数据库种子及后台任务。
    from app.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


@pytest.fixture(autouse=True)
def _isolated_release_storage(tmp_path, monkeypatch) -> None:
    """Point release storage at a tmp dir so tests don't touch real releases.

    Also blanks the COS settings so the local-disk fallback path is exercised
    by default; the COS-mode tests opt in by re-setting them + patching the
    client factory.
    """
    monkeypatch.setattr(settings, "storage_root", str(tmp_path))
    monkeypatch.setattr(settings, "app_release_token", "secret-token")
    monkeypatch.setattr(settings, "cos_bucket", "")
    monkeypatch.setattr(settings, "cos_region", "")
    monkeypatch.setattr(settings, "cos_secret_id", "")
    monkeypatch.setattr(settings, "cos_secret_key", "")


async def test_version_null_when_nothing_published(client: AsyncClient) -> None:
    res = await client.get("/api/v1/app/version")
    assert res.status_code == 200
    assert res.json()["data"] is None


async def test_download_404_when_nothing_published(client: AsyncClient) -> None:
    res = await client.get("/api/v1/app/download")
    assert res.status_code == 404


async def test_publish_then_version_and_download(client: AsyncClient) -> None:
    apk = b"PK\x03\x04" + b"\x00" * 2048  # zip magic + filler
    pub = await client.post(
        "/api/v1/app/release",
        data={"version_name": "0.2.0", "version_code": "3", "notes": "新增检查更新"},
        files={"file": ("wo.apk", apk, "application/vnd.android.package-archive")},
        headers={"X-Release-Token": "secret-token"},
    )
    assert pub.status_code == 200, pub.text
    data = pub.json()["data"]
    assert data["version_name"] == "0.2.0"
    assert data["version_code"] == 3
    assert data["size"] == len(apk)
    assert data["download_url"] == "/api/v1/app/download?v=3"

    ver = await client.get("/api/v1/app/version")
    assert ver.json()["data"]["version_code"] == 3
    assert ver.json()["data"]["notes"] == "新增检查更新"

    dl = await client.get("/api/v1/app/download")
    assert dl.status_code == 200
    assert dl.content == apk
    assert dl.headers["content-type"] == "application/vnd.android.package-archive"


async def test_publish_replaces_previous_release(client: AsyncClient) -> None:
    for code, body in ((1, b"PK\x03\x04old"), (2, b"PK\x03\x04new-build")):
        await client.post(
            "/api/v1/app/release",
            data={"version_name": f"0.{code}.0", "version_code": str(code)},
            files={"file": ("wo.apk", body, "application/octet-stream")},
            headers={"X-Release-Token": "secret-token"},
        )
    ver = await client.get("/api/v1/app/version")
    assert ver.json()["data"]["version_code"] == 2
    dl = await client.get("/api/v1/app/download")
    assert dl.content == b"PK\x03\x04new-build"


async def test_publish_rejects_wrong_token(client: AsyncClient) -> None:
    res = await client.post(
        "/api/v1/app/release",
        data={"version_name": "0.2.0", "version_code": "3"},
        files={"file": ("wo.apk", b"PK\x03\x04", "application/octet-stream")},
        headers={"X-Release-Token": "wrong"},
    )
    assert res.status_code == 401


async def test_publish_rejects_missing_token(client: AsyncClient) -> None:
    res = await client.post(
        "/api/v1/app/release",
        data={"version_name": "0.2.0", "version_code": "3"},
        files={"file": ("wo.apk", b"PK\x03\x04", "application/octet-stream")},
    )
    assert res.status_code == 401


async def test_publish_disabled_when_token_unset(client: AsyncClient, monkeypatch) -> None:
    monkeypatch.setattr(settings, "app_release_token", "")
    res = await client.post(
        "/api/v1/app/release",
        data={"version_name": "0.2.0", "version_code": "3"},
        files={"file": ("wo.apk", b"PK\x03\x04", "application/octet-stream")},
        headers={"X-Release-Token": "anything"},
    )
    assert res.status_code == 403


# ---- COS-mode tests --------------------------------------------------------
#
# 用模拟客户端校验上传的对象与内容。版本查询保留稳定入口，
# 实际下载时才跳转到带临时签名的 COS 地址。


class _FakeCos:
    """Records put_object calls + reads back the temp file we received."""

    def __init__(self) -> None:
        self.puts: list[tuple[str, bytes, str]] = []
        self.signs: list[tuple[str, int]] = []

    def put_object(self, key: str, local_path: Path, content_type: str) -> None:
        self.puts.append((key, local_path.read_bytes(), content_type))

    def object_url(self, key: str) -> str:
        return f"https://fake-bucket.cos.ap-shanghai.myqcloud.com/{key}"

    def presigned_get_url(self, object_url: str, *, ttl_seconds: int) -> str:
        self.signs.append((object_url, ttl_seconds))
        return f"{object_url}?q-signature=ticket-{len(self.signs)}"


@pytest.fixture
def _cos_mode(monkeypatch, tmp_path) -> _FakeCos:
    """Switch the publish flow into COS mode with a fake client."""
    monkeypatch.setattr(settings, "cos_bucket", "fake-bucket")
    monkeypatch.setattr(settings, "cos_region", "ap-shanghai")
    monkeypatch.setattr(settings, "cos_secret_id", "id")
    monkeypatch.setattr(settings, "cos_secret_key", "key")
    monkeypatch.setattr(settings, "cos_apk_prefix", "app-release")

    fake = _FakeCos()
    # Patch the symbol the service module actually calls — replacing the
    # factory in app.core.cos alone wouldn't help because app_release imports
    # `get_cos_client` by name into its own namespace.
    from app.services import app_release as svc

    monkeypatch.setattr(svc, "get_cos_client", lambda: fake)
    return fake


async def test_cos_publish_uploads_and_returns_download_entry(
    client: AsyncClient, _cos_mode: _FakeCos, tmp_path
) -> None:
    apk = b"PK\x03\x04" + b"\x00" * 1024
    pub = await client.post(
        "/api/v1/app/release",
        data={"version_name": "0.3.0", "version_code": "5", "notes": "上 COS"},
        files={"file": ("wo.apk", apk, "application/vnd.android.package-archive")},
        headers={"X-Release-Token": "secret-token"},
    )
    assert pub.status_code == 200, pub.text
    data = pub.json()["data"]

    # put_object called exactly once with the version-stamped key + full body.
    assert len(_cos_mode.puts) == 1
    key, body, content_type = _cos_mode.puts[0]
    assert key == "app-release/wo-5.bin"
    assert body == apk
    # Uploaded as octet-stream to bypass Tencent Cloud's DownloadForbidden
    # filter; the App installs by local content-type, not remote.
    assert content_type == "application/octet-stream"

    # 发布和版本查询只返回稳定入口，等用户真正下载时再签名。
    assert data["download_url"] == "/api/v1/app/download?v=5"

    # /version surfaces the same URL on the next read.
    ver = await client.get("/api/v1/app/version")
    assert ver.json()["data"]["download_url"] == data["download_url"]

    # Manifest persisted the storage marker so a process restart keeps the
    # COS-mode behaviour even without re-publishing.
    manifest_raw = json.loads(
        (Path(settings.storage_root) / "app-release" / "manifest.json").read_text(
            encoding="utf-8"
        )
    )
    assert manifest_raw["storage"] == "cos"
    assert manifest_raw["cos_url"].endswith("/app-release/wo-5.bin")
    assert "?" not in manifest_raw["cos_url"]
    assert _cos_mode.signs == []

    # No local APK left on disk in COS mode — bandwidth offload is the point.
    assert not (Path(settings.storage_root) / "app-release" / "wo-release.apk").exists()


async def test_cos_download_endpoint_redirects_to_cos(
    client: AsyncClient, _cos_mode: _FakeCos
) -> None:
    # Publish in COS mode first.
    await client.post(
        "/api/v1/app/release",
        data={"version_name": "0.3.0", "version_code": "5"},
        files={"file": ("wo.apk", b"PK\x03\x04xx", "application/octet-stream")},
        headers={"X-Release-Token": "secret-token"},
    )

    # The legacy /download path should 302 to COS so any old client with the
    # relative URL baked in still gets the new APK.
    dl = await client.get("/api/v1/app/download", follow_redirects=False)
    assert dl.status_code == 302
    assert dl.headers["location"] == (
        "https://fake-bucket.cos.ap-shanghai.myqcloud.com/app-release/wo-5.bin"
        "?q-signature=ticket-1"
    )
    assert dl.headers["cache-control"] == "no-store"
    again = await client.get("/api/v1/app/download?v=5", follow_redirects=False)
    assert again.status_code == 302
    assert again.headers["location"].endswith("?q-signature=ticket-2")
    assert _cos_mode.signs == [
        (_cos_mode.object_url("app-release/wo-5.bin"), 3600),
        (_cos_mode.object_url("app-release/wo-5.bin"), 3600),
    ]


@pytest.fixture
def legacy_cos_manifest(tmp_path):
    # 模拟已发布版本，不重新上传文件，也不迁移 manifest。
    url = "https://fake-bucket.cos.ap-shanghai.myqcloud.com/old-prefix/wo-57.bin"
    release_dir = tmp_path / "app-release"
    release_dir.mkdir()
    (release_dir / "manifest.json").write_text(json.dumps({
        "version_name": "2.1.7", "version_code": 57, "notes": "旧版",
        "size": 123, "sha256": "abc", "published_at": "2026-10-29T02:11:43+00:00",
        "storage": "cos", "cos_url": url,
    }), encoding="utf-8")
    return url


async def test_legacy_manifest_download_uses_persisted_object(
    client, _cos_mode, legacy_cos_manifest, monkeypatch,
):
    monkeypatch.setattr(settings, "cos_apk_prefix", "new-prefix")
    ver = await client.get("/api/v1/app/version")
    assert ver.json()["data"]["download_url"] == "/api/v1/app/download?v=57"
    dl = await client.get(ver.json()["data"]["download_url"], follow_redirects=False)
    assert dl.status_code == 302
    assert dl.headers["location"] == f"{legacy_cos_manifest}?q-signature=ticket-1"
    assert _cos_mode.puts == []


async def test_cos_download_without_config_does_not_expose_unsigned_url(
    client, legacy_cos_manifest,
):
    assert (await client.get("/api/v1/app/version")).status_code == 200
    dl = await client.get("/api/v1/app/download", follow_redirects=False)
    assert dl.status_code == 503
    assert "location" not in dl.headers
    assert legacy_cos_manifest not in dl.text


async def test_cos_download_with_changed_bucket_fails_closed(
    client, legacy_cos_manifest, monkeypatch,
):
    from app.services import app_release as svc

    cos = _CosSdkClient(CosConfig("different-bucket", "ap-shanghai", "id", "key"))
    monkeypatch.setattr(svc, "get_cos_client", lambda: cos)
    dl = await client.get("/api/v1/app/download", follow_redirects=False)
    assert dl.status_code == 503
    assert "location" not in dl.headers


def test_cos_sdk_upload_sets_private_acl(tmp_path):
    cos = _CosSdkClient(CosConfig("fake-bucket", "ap-shanghai", "id", "key"))
    cos._client = Mock()
    apk = tmp_path / "release.apk"
    cos.put_object("app-release/wo-58.bin", apk, "application/octet-stream")
    cos._client.upload_file.assert_called_once_with(
        Bucket="fake-bucket", Key="app-release/wo-58.bin", LocalFilePath=str(apk),
        ContentType="application/octet-stream", EnableMD5=False, ACL="private",
    )


@pytest.mark.parametrize("key", ["old-prefix/wo-57.bin", "发布 包/a+b%20.bin"])
def test_cos_sdk_signs_stored_path_with_one_hour_expiry(key, monkeypatch):
    # SDK 生成签名不需要网络；直接验证真实签名结果及对象路径编码。
    cos = _CosSdkClient(CosConfig("fake-bucket", "ap-shanghai", "id", "key"))
    now = 1700000000
    monkeypatch.setattr("qcloud_cos.cos_auth.time", Mock(time=lambda: now))
    object_url = cos.object_url(key)
    signed = cos.presigned_get_url(object_url, ttl_seconds=3600)
    assert urlsplit(signed).path == urlsplit(object_url).path
    query = parse_qs(urlsplit(signed).query)
    assert query["q-signature"][0]
    start, end = map(int, query["q-sign-time"][0].split(";"))
    # SDK 将起始时间回拨 60 秒以容忍时钟偏差，到期时间仍为当前时刻 + TTL。
    assert start <= now
    assert end == now + 3600


@pytest.mark.parametrize("url", [
    "https://other-bucket.cos.ap-shanghai.myqcloud.com/a.bin",
    "http://fake-bucket.cos.ap-shanghai.myqcloud.com/a.bin",
    "https://fake-bucket.cos.ap-shanghai.myqcloud.com/",
    "https://fake-bucket.cos.ap-shanghai.myqcloud.com/a.bin?q-signature=stale",
    "https://fake-bucket.cos.ap-shanghai.myqcloud.com/a.bin#fragment",
])
def test_cos_sdk_rejects_invalid_manifest_url(url):
    cos = _CosSdkClient(CosConfig("fake-bucket", "ap-shanghai", "id", "key"))
    with pytest.raises(ValueError, match="does not match"):
        cos.presigned_get_url(url, ttl_seconds=3600)
