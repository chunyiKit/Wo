"""Family recipe menu H5 share tests."""

import re
import uuid
from io import BytesIO

from httpx import AsyncClient
from PIL import Image
from sqlmodel import select

from app.core.config import settings
from app.core.database import async_session_maker
from app.models.notification import Notification
from app.models.push_outbox import PushOutbox

XIAOBAO = {"X-User-Id": "019000a0-1100-7000-8000-000000000003"}


def _png_bytes(color: str = "orange") -> bytes:
    buf = BytesIO()
    Image.new("RGB", (8, 8), color).save(buf, format="PNG")
    return buf.getvalue()


async def _create_family(client: AsyncClient) -> str:
    resp = await client.post(
        "/api/v1/families", json={"name": f"菜单分享测试-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code in (200, 201), resp.text
    return resp.json()["data"]["id"]


async def _add_recipe(client: AsyncClient, fid: str, **overrides: object) -> dict:
    payload: dict[str, object] = {
        "name": "番茄炒蛋",
        "emoji": "🍅",
        "category": "晚餐",
        "minutes": 15,
        "difficulty": 1,
        "servings": 2,
        "ingredients": [
            {"name": "番茄", "amount": "2个"},
            {"name": "鸡蛋", "amount": "3个"},
        ],
        "steps": ["绝密步骤一：大火热油", "绝密步骤二：加秘密调料"],
        "note": "酸甜下饭",
    }
    payload.update(overrides)
    resp = await client.post(
        f"/api/v1/families/{fid}/plugins/recipe/recipes", json=payload
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


async def test_share_lifecycle_idempotent_and_revoke(
    client: AsyncClient, monkeypatch
) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "share_base_url", "http://198.51.100.10:8088")

    fid = await _create_family(client)

    # Disabled by default.
    initial = await client.get(f"/api/v1/families/{fid}/plugins/recipe/share")
    assert initial.status_code == 200
    assert initial.json()["data"] == {
        "enabled": False,
        "token": None,
        "share_url": None,
        "created_at": None,
    }

    # Enable generates a permanent token + URL pointing at SHARE_BASE_URL.
    enabled = await client.post(f"/api/v1/families/{fid}/plugins/recipe/share")
    assert enabled.status_code == 200, enabled.text
    data = enabled.json()["data"]
    assert data["enabled"] is True
    token1 = data["token"]
    assert token1 and len(token1) >= 12
    assert data["share_url"] == f"http://198.51.100.10:8088/s/recipe/{token1}"
    assert data["created_at"] is not None

    # Idempotent: calling POST again reuses the active token.
    again = await client.post(f"/api/v1/families/{fid}/plugins/recipe/share")
    assert again.status_code == 200
    assert again.json()["data"]["token"] == token1

    # Public H5 page works without auth even when menu is empty.
    page = await client.get(f"/s/recipe/{token1}", headers={"X-User-Id": ""})
    assert page.status_code == 200
    assert "text/html" in page.headers["content-type"]
    assert "还没有菜谱" in page.text

    # Disable revokes the link immediately.
    disabled = await client.delete(f"/api/v1/families/{fid}/plugins/recipe/share")
    assert disabled.status_code == 200
    assert disabled.json()["data"]["enabled"] is False

    # Old token now returns an HTML 404 page (not JSON envelope).
    revoked_page = await client.get(f"/s/recipe/{token1}")
    assert revoked_page.status_code == 404
    assert "text/html" in revoked_page.headers["content-type"]
    assert "菜单分享已关闭" in revoked_page.text

    # Re-enabling mints a brand-new token; old token stays dead.
    reenabled = await client.post(f"/api/v1/families/{fid}/plugins/recipe/share")
    token2 = reenabled.json()["data"]["token"]
    assert token2 != token1
    assert (await client.get(f"/s/recipe/{token1}")).status_code == 404
    assert (await client.get(f"/s/recipe/{token2}")).status_code == 200


async def test_public_menu_hides_steps_and_author_and_escapes_xss(
    client: AsyncClient,
) -> None:
    fid = await _create_family(client)
    recipe = await _add_recipe(
        client,
        fid,
        name='秘制<script>alert("xss")</script>排骨',
        category="晚餐",
        steps=["不可外传的炒糖色秘诀"],
        note="微甜不腻",
    )
    author_name = recipe["creator_name"]
    assert author_name  # sanity check: internal API does have creator_name

    # Upload a cover photo for this recipe.
    up = await client.post(
        f"/api/v1/families/{fid}/plugins/recipe/recipes/{recipe['id']}/cover",
        files={"file": ("cover.png", _png_bytes(), "image/png")},
    )
    assert up.status_code == 200

    token = (
        await client.post(f"/api/v1/families/{fid}/plugins/recipe/share")
    ).json()["data"]["token"]

    resp = await client.get(f"/s/recipe/{token}")
    assert resp.status_code == 200
    body = resp.text

    # Security headers present.
    assert resp.headers.get("x-robots-tag") == "noindex, nofollow"
    assert resp.headers.get("referrer-policy") == "no-referrer"
    assert resp.headers.get("cache-control") == "no-store"
    csp = resp.headers.get("content-security-policy") or ""
    assert "default-src 'none'" in csp
    assert "connect-src 'self'" in csp
    assert f"/s/recipe/{token}/orders" in body

    # Dish metadata & ingredients present; raw XSS escaped.
    assert "&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;" in body
    assert "<script>alert(" not in body
    assert "番茄" in body
    assert "微甜不腻" in body
    assert f"/s/recipe/{token}/covers/{recipe['id']}?v=1" in body

    # Privacy guarantees: steps, author name, and family_id never leak into H5.
    assert "不可外传的炒糖色秘诀" not in body
    assert author_name not in body
    assert fid not in body

    # Newly added recipe shows up immediately without regenerating link.
    await _add_recipe(client, fid, name="蒜蓉西兰花", category="午餐", steps=["焯水"])
    refreshed = await client.get(f"/s/recipe/{token}")
    assert refreshed.status_code == 200
    assert "蒜蓉西兰花" in refreshed.text
    assert "共 2 道菜" in refreshed.text


async def test_public_cover_is_scoped_to_shared_family(client: AsyncClient) -> None:
    fid_a = await _create_family(client)
    fid_b = await _create_family(client)

    recipe_a = await _add_recipe(client, fid_a, name="A家红烧肉")
    recipe_b = await _add_recipe(client, fid_b, name="B家机密菜")
    recipe_no_cover = await _add_recipe(client, fid_a, name="无封面蛋花汤")

    await client.post(
        f"/api/v1/families/{fid_a}/plugins/recipe/recipes/{recipe_a['id']}/cover",
        files={"file": ("a.png", _png_bytes("red"), "image/png")},
    )
    await client.post(
        f"/api/v1/families/{fid_b}/plugins/recipe/recipes/{recipe_b['id']}/cover",
        files={"file": ("b.png", _png_bytes("blue"), "image/png")},
    )

    token_a = (
        await client.post(f"/api/v1/families/{fid_a}/plugins/recipe/share")
    ).json()["data"]["token"]

    # Same-family cover is readable via share token.
    ok_cover = await client.get(f"/s/recipe/{token_a}/covers/{recipe_a['id']}?v=1")
    assert ok_cover.status_code == 200
    assert ok_cover.headers["content-type"] == "image/png"
    assert ok_cover.content[:8] == b"\x89PNG\r\n\x1a\n"

    # Cross-family recipe cover MUST be rejected with 404.
    cross_cover = await client.get(f"/s/recipe/{token_a}/covers/{recipe_b['id']}?v=1")
    assert cross_cover.status_code == 404

    # Recipe without cover returns 404.
    no_cover = await client.get(
        f"/s/recipe/{token_a}/covers/{recipe_no_cover['id']}"
    )
    assert no_cover.status_code == 404

    # Once revoked, cover stops working immediately too.
    await client.delete(f"/api/v1/families/{fid_a}/plugins/recipe/share")
    revoked_cover = await client.get(
        f"/s/recipe/{token_a}/covers/{recipe_a['id']}?v=1"
    )
    assert revoked_cover.status_code == 404


async def test_share_management_requires_membership(client: AsyncClient) -> None:
    fid = await _create_family(client)
    for method in ("GET", "POST", "DELETE"):
        resp = await client.request(
            method,
            f"/api/v1/families/{fid}/plugins/recipe/share",
            headers=XIAOBAO,
        )
        assert resp.status_code in (403, 404)


async def _invite_and_join(
    client: AsyncClient, fid: str, joiner_headers: dict[str, str]
) -> None:
    inv = await client.post(
        f"/api/v1/families/{fid}/invitations", json={"role": "member"}
    )
    assert inv.status_code in (200, 201), inv.text
    code = inv.json()["data"]["code"]
    joined = await client.post(
        f"/api/v1/invitations/{code}/accept", headers=joiner_headers
    )
    assert joined.status_code == 200, joined.text


async def test_public_order_creates_record_notifies_family_and_keeps_snapshot(
    client: AsyncClient, monkeypatch
) -> None:
    monkeypatch.setattr(settings, "push_enabled", True)

    fid = await _create_family(client)
    await _invite_and_join(client, fid, XIAOBAO)

    r1 = await _add_recipe(client, fid, name="番茄炒蛋", emoji="🍅", category="晚餐")
    r2 = await _add_recipe(client, fid, name="红烧肉", emoji="🥩", category="晚餐")
    await client.post(
        f"/api/v1/families/{fid}/plugins/recipe/recipes/{r1['id']}/cover",
        files={"file": ("r1.png", _png_bytes("red"), "image/png")},
    )

    token = (
        await client.post(f"/api/v1/families/{fid}/plugins/recipe/share")
    ).json()["data"]["token"]

    # Guest submits an order without login (duplicate recipe_id merges quantities).
    submit = await client.post(
        f"/s/recipe/{token}/orders",
        headers={"X-User-Id": ""},
        json={
            "items": [
                {"recipe_id": r1["id"], "quantity": 1},
                {"recipe_id": r2["id"], "quantity": 1},
                {"recipe_id": r1["id"], "quantity": 1},
            ],
            "diner_name": "  小宝  ",
            "note": "  少辣不要香菜  ",
        },
    )
    assert submit.status_code == 201, submit.text
    receipt = submit.json()["data"]
    assert receipt["diner_name"] == "小宝"
    assert receipt["note"] == "少辣不要香菜"
    assert receipt["dish_count"] == 2
    assert receipt["total_quantity"] == 3
    assert re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$", receipt["ordered_at_label"])
    assert "family_id" not in receipt
    assert [(i["name"], i["quantity"]) for i in receipt["items"]] == [
        ("番茄炒蛋", 2),
        ("红烧肉", 1),
    ]
    order_id = receipt["id"]

    # Both active family members receive in-app notification + push outbox intent.
    expected_deeplink = f"wo://family/{fid}/plugins/recipe?order={order_id}"
    async with async_session_maker() as session:
        notifs = list(
            (
                await session.execute(
                    select(Notification).where(
                        Notification.family_id == uuid.UUID(fid),
                        Notification.type == "recipe_order_created",
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(notifs) == 2
        for n in notifs:
            assert n.icon_emoji == "🛎️"
            assert "小宝点菜啦" in n.title
            assert "番茄炒蛋×2" in n.body
            assert "红烧肉" in n.body
            assert "少辣不要香菜" in n.body
            assert n.deeplink == expected_deeplink
            outbox = (
                await session.execute(
                    select(PushOutbox).where(PushOutbox.notification_id == n.id)
                )
            ).scalar_one_or_none()
            assert outbox is not None
            assert outbox.status == "pending"

    # Family member can list orders and inspect full detail with live cover_url.
    listed = await client.get(f"/api/v1/families/{fid}/plugins/recipe/orders")
    assert listed.status_code == 200, listed.text
    orders = listed.json()["data"]
    assert len(orders) == 1
    assert orders[0]["id"] == order_id
    assert orders[0]["dish_count"] == 2
    assert orders[0]["total_quantity"] == 3
    assert orders[0]["items"][0]["recipe_exists"] is True
    assert orders[0]["items"][0]["cover_url"] is not None
    assert orders[0]["items"][1]["recipe_exists"] is True
    assert orders[0]["items"][1]["cover_url"] is None

    # Deleting a recipe later preserves the historical order snapshot cleanly.
    deleted_recipe = await client.delete(
        f"/api/v1/families/{fid}/plugins/recipe/recipes/{r1['id']}"
    )
    assert deleted_recipe.status_code == 200

    detail = await client.get(
        f"/api/v1/families/{fid}/plugins/recipe/orders/{order_id}",
        headers=XIAOBAO,
    )
    assert detail.status_code == 200, detail.text
    detail_data = detail.json()["data"]
    assert detail_data["items"][0]["name"] == "番茄炒蛋"
    assert detail_data["items"][0]["quantity"] == 2
    assert detail_data["items"][0]["recipe_exists"] is False
    assert detail_data["items"][0]["cover_url"] is None
    assert detail_data["items"][1]["recipe_exists"] is True

    # Order record can be deleted by a family member.
    removed = await client.delete(
        f"/api/v1/families/{fid}/plugins/recipe/orders/{order_id}"
    )
    assert removed.status_code == 200
    assert (
        await client.get(f"/api/v1/families/{fid}/plugins/recipe/orders/{order_id}")
    ).status_code == 404


async def test_public_order_validation_scoping_revocation_and_permissions(
    client: AsyncClient,
) -> None:
    fid_a = await _create_family(client)
    fid_b = await _create_family(client)
    recipe_a = await _add_recipe(client, fid_a, name="A家招牌菜")
    recipe_b = await _add_recipe(client, fid_b, name="B家私房菜")

    token_a = (
        await client.post(f"/api/v1/families/{fid_a}/plugins/recipe/share")
    ).json()["data"]["token"]

    # Empty items rejected by schema validation.
    empty_res = await client.post(
        f"/s/recipe/{token_a}/orders",
        headers={"X-User-Id": ""},
        json={"items": []},
    )
    assert empty_res.status_code == 422

    # Cross-family recipe_id rejected with 400.
    cross_res = await client.post(
        f"/s/recipe/{token_a}/orders",
        headers={"X-User-Id": ""},
        json={"items": [{"recipe_id": recipe_b["id"], "quantity": 1}]},
    )
    assert cross_res.status_code == 400

    # Merged quantity exceeding cap (20) rejected with 400.
    over_qty = await client.post(
        f"/s/recipe/{token_a}/orders",
        headers={"X-User-Id": ""},
        json={
            "items": [
                {"recipe_id": recipe_a["id"], "quantity": 15},
                {"recipe_id": recipe_a["id"], "quantity": 10},
            ]
        },
    )
    assert over_qty.status_code == 400

    # Valid minimal order (no diner_name, no note).
    ok_res = await client.post(
        f"/s/recipe/{token_a}/orders",
        headers={"X-User-Id": ""},
        json={"items": [{"recipe_id": recipe_a["id"], "quantity": 1}]},
    )
    assert ok_res.status_code == 201, ok_res.text
    order_id = ok_res.json()["data"]["id"]

    # Non-member cannot read or delete family orders.
    assert (
        await client.get(
            f"/api/v1/families/{fid_a}/plugins/recipe/orders", headers=XIAOBAO
        )
    ).status_code in (403, 404)
    assert (
        await client.get(
            f"/api/v1/families/{fid_a}/plugins/recipe/orders/{order_id}",
            headers=XIAOBAO,
        )
    ).status_code in (403, 404)
    assert (
        await client.delete(
            f"/api/v1/families/{fid_a}/plugins/recipe/orders/{order_id}",
            headers=XIAOBAO,
        )
    ).status_code in (403, 404)

    # Cross-family order ID read returns 404 even for member of family B.
    assert (
        await client.get(f"/api/v1/families/{fid_b}/plugins/recipe/orders/{order_id}")
    ).status_code == 404

    # Revoking share immediately stops public ordering.
    await client.delete(f"/api/v1/families/{fid_a}/plugins/recipe/share")
    revoked_order = await client.post(
        f"/s/recipe/{token_a}/orders",
        headers={"X-User-Id": ""},
        json={"items": [{"recipe_id": recipe_a["id"], "quantity": 1}]},
    )
    assert revoked_order.status_code == 404


async def test_public_order_rate_limit(client: AsyncClient) -> None:
    fid = await _create_family(client)
    recipe = await _add_recipe(client, fid, name="蛋炒饭")
    token = (
        await client.post(f"/api/v1/families/{fid}/plugins/recipe/share")
    ).json()["data"]["token"]

    for _ in range(10):
        res = await client.post(
            f"/s/recipe/{token}/orders",
            headers={"X-User-Id": ""},
            json={"items": [{"recipe_id": recipe["id"], "quantity": 1}]},
        )
        assert res.status_code == 201, res.text

    throttled = await client.post(
        f"/s/recipe/{token}/orders",
        headers={"X-User-Id": ""},
        json={"items": [{"recipe_id": recipe["id"], "quantity": 1}]},
    )
    assert throttled.status_code == 429


async def test_public_order_respects_recipe_notification_mute(
    client: AsyncClient,
) -> None:
    fid = await _create_family(client)
    await _invite_and_join(client, fid, XIAOBAO)
    recipe = await _add_recipe(client, fid, name="宫保鸡丁")
    token = (
        await client.post(f"/api/v1/families/{fid}/plugins/recipe/share")
    ).json()["data"]["token"]

    # XIAOBAO mutes recipe notifications; default owner keeps them enabled.
    muted = await client.patch(
        "/api/v1/me/notification-preferences",
        json={"sources": {"recipe": False}},
        headers=XIAOBAO,
    )
    assert muted.status_code == 200

    try:
        res = await client.post(
            f"/s/recipe/{token}/orders",
            headers={"X-User-Id": ""},
            json={"items": [{"recipe_id": recipe["id"], "quantity": 1}]},
        )
        assert res.status_code == 201, res.text

        async with async_session_maker() as session:
            notifs = list(
                (
                    await session.execute(
                        select(Notification).where(
                            Notification.family_id == uuid.UUID(fid),
                            Notification.type == "recipe_order_created",
                        )
                    )
                )
                .scalars()
                .all()
            )
            recipient_ids = {str(n.user_id) for n in notifs}
            assert len(recipient_ids) == 1
            assert XIAOBAO["X-User-Id"] not in recipient_ids
    finally:
        await client.patch(
            "/api/v1/me/notification-preferences",
            json={"sources": {"recipe": True}},
            headers=XIAOBAO,
        )
