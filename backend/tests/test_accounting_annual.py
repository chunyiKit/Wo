"""Annual accounting summary tests — totals, budget progress, months, categories, and boundaries."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from httpx import AsyncClient

from app.core.database import async_session_maker
from app.plugins.accounting.models import Transaction

XIAOBAO = {"X-User-Id": "019000a0-1100-7000-8000-000000000003"}
SHANGHAI = ZoneInfo("Asia/Shanghai")


async def _create_family(client: AsyncClient) -> str:
    response = await client.post(
        "/api/v1/families",
        json={"name": f"年度记账测试-{uuid.uuid4().hex[:8]}"},
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


async def _seed_txn(
    family_id: str,
    *,
    amount: str,
    category: str = "dining",
    created_at: datetime,
    exclude_from_budget: bool = False,
) -> None:
    async with async_session_maker() as session:
        session.add(
            Transaction(
                family_id=UUID(family_id),
                amount=Decimal(amount),
                category=category,
                created_at=created_at,
                exclude_from_budget=exclude_from_budget,
            )
        )
        await session.commit()


async def test_annual_summary_empty_year_with_and_without_budget(
    client: AsyncClient,
) -> None:
    fid = await _create_family(client)
    resp = await client.get(
        f"/api/v1/families/{fid}/plugins/accounting/annual-summary?year=2025"
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["year"] == 2025
    assert Decimal(data["year_total"]) == Decimal("0")
    assert Decimal(data["budgeted_total"]) == Decimal("0")
    assert Decimal(data["excluded_total"]) == Decimal("0")
    assert data["monthly_budget"] is None
    assert data["annual_budget"] is None
    assert data["remaining"] is None
    assert data["transaction_count"] == 0
    assert data["active_months"] == 0
    assert Decimal(data["monthly_average"]) == Decimal("0")
    assert data["over_budget_months"] == 0
    assert data["within_budget_months"] == 0
    assert len(data["months"]) == 12
    assert [m["month"] for m in data["months"]] == list(range(1, 13))
    assert all(m["remaining"] is None and m["count"] == 0 for m in data["months"])
    assert data["categories"] == []
    assert 2025 in data["available_years"]

    await client.put(
        f"/api/v1/families/{fid}/plugins/accounting/budget",
        json={"monthly_amount": "2000.00"},
    )
    with_budget = (
        await client.get(
            f"/api/v1/families/{fid}/plugins/accounting/annual-summary?year=2025"
        )
    ).json()["data"]
    assert Decimal(with_budget["monthly_budget"]) == Decimal("2000.00")
    assert Decimal(with_budget["annual_budget"]) == Decimal("24000.00")
    assert Decimal(with_budget["remaining"]) == Decimal("24000.00")
    assert with_budget["within_budget_months"] == 0
    assert with_budget["over_budget_months"] == 0
    assert all(
        Decimal(m["remaining"]) == Decimal("2000.00") for m in with_budget["months"]
    )


async def test_annual_summary_aggregates_months_categories_and_excluded(
    client: AsyncClient,
) -> None:
    fid = await _create_family(client)
    other = await _create_family(client)
    await client.put(
        f"/api/v1/families/{fid}/plugins/accounting/budget",
        json={"monthly_amount": "1000.00"},
    )
    custom = (
        await client.post(
            f"/api/v1/families/{fid}/plugins/accounting/categories",
            json={"label": "旅行", "emoji": "✈️"},
        )
    ).json()["data"]

    # 2025 年：1 月 800（达标）、3 月预算内 1400 + 预算外 400 = 1800（超支）、12 月 300（达标）。
    await _seed_txn(
        fid,
        amount="600.00",
        category="dining",
        created_at=datetime(2025, 1, 10, 12, tzinfo=SHANGHAI).astimezone(UTC),
    )
    await _seed_txn(
        fid,
        amount="200.00",
        category="pet",
        created_at=datetime(2025, 1, 20, 12, tzinfo=SHANGHAI).astimezone(UTC),
    )
    await _seed_txn(
        fid,
        amount="900.00",
        category="shopping",
        created_at=datetime(2025, 3, 5, 12, tzinfo=SHANGHAI).astimezone(UTC),
    )
    await _seed_txn(
        fid,
        amount="500.00",
        category="car",
        created_at=datetime(2025, 3, 12, 12, tzinfo=SHANGHAI).astimezone(UTC),
    )
    await _seed_txn(
        fid,
        amount="400.00",
        category="dining",
        created_at=datetime(2025, 3, 18, 12, tzinfo=SHANGHAI).astimezone(UTC),
        exclude_from_budget=True,
    )
    await _seed_txn(
        fid,
        amount="300.00",
        category=custom["code"],
        created_at=datetime(2025, 12, 15, 12, tzinfo=SHANGHAI).astimezone(UTC),
    )
    # 2024 年记录与其他家庭 2025 年记录不应混入。
    await _seed_txn(
        fid,
        amount="999.00",
        category="dining",
        created_at=datetime(2024, 6, 1, 12, tzinfo=SHANGHAI).astimezone(UTC),
    )
    await _seed_txn(
        other,
        amount="8888.00",
        category="shopping",
        created_at=datetime(2025, 5, 1, 12, tzinfo=SHANGHAI).astimezone(UTC),
    )

    resp = await client.get(
        f"/api/v1/families/{fid}/plugins/accounting/annual-summary?year=2025"
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["year"] == 2025
    assert Decimal(data["year_total"]) == Decimal("2900.00")
    assert Decimal(data["budgeted_total"]) == Decimal("2500.00")
    assert Decimal(data["excluded_total"]) == Decimal("400.00")
    assert Decimal(data["monthly_budget"]) == Decimal("1000.00")
    assert Decimal(data["annual_budget"]) == Decimal("12000.00")
    # 年度剩余只扣预算内支出 2500，不扣预算外 400。
    assert Decimal(data["remaining"]) == Decimal("9500.00")
    assert data["transaction_count"] == 6
    assert data["active_months"] == 3
    assert Decimal(data["monthly_average"]) == Decimal("966.67")
    assert data["within_budget_months"] == 2
    assert data["over_budget_months"] == 1
    assert 2025 in data["available_years"]
    assert 2024 in data["available_years"]
    assert data["available_years"] == sorted(data["available_years"], reverse=True)

    months = {m["month"]: m for m in data["months"]}
    assert Decimal(months[1]["total"]) == Decimal("800.00")
    assert Decimal(months[1]["remaining"]) == Decimal("200.00")
    assert months[1]["count"] == 2

    assert Decimal(months[3]["total"]) == Decimal("1800.00")
    assert Decimal(months[3]["budgeted_total"]) == Decimal("1400.00")
    assert Decimal(months[3]["excluded_total"]) == Decimal("400.00")
    assert Decimal(months[3]["remaining"]) == Decimal("-400.00")
    assert months[3]["count"] == 3

    assert Decimal(months[12]["total"]) == Decimal("300.00")
    assert Decimal(months[12]["remaining"]) == Decimal("700.00")
    assert months[12]["count"] == 1

    # 分类按总支出降序排列，且包含预算内/预算外拆分。
    cats = data["categories"]
    assert [c["category"] for c in cats] == [
        "dining",
        "shopping",
        "car",
        custom["code"],
        "pet",
    ]
    assert Decimal(cats[0]["total"]) == Decimal("1000.00")
    assert Decimal(cats[0]["budgeted_total"]) == Decimal("600.00")
    assert Decimal(cats[0]["excluded_total"]) == Decimal("400.00")
    assert cats[0]["count"] == 2

    # 按年筛选明细列表只返回该年 6 笔。
    year_txns = (
        await client.get(
            f"/api/v1/families/{fid}/plugins/accounting/transactions?year=2025"
        )
    ).json()["data"]
    assert len(year_txns) == 6


async def test_annual_summary_beijing_year_boundary(client: AsyncClient) -> None:
    """北京时间跨年零点前后两笔支出应严格归入各自的自然年，并与月度汇总一致。"""
    fid = await _create_family(client)
    # 2025-12-31 23:59:59 北京时间 = 2025-12-31 15:59:59 UTC
    end_2025 = datetime(2025, 12, 31, 23, 59, 59, tzinfo=SHANGHAI).astimezone(UTC)
    # 2026-01-01 00:00:01 北京时间 = 2025-12-31 16:00:01 UTC（UTC 仍在 2025 年！）
    start_2026 = datetime(2026, 1, 1, 0, 0, 1, tzinfo=SHANGHAI).astimezone(UTC)

    await _seed_txn(fid, amount="111.00", category="dining", created_at=end_2025)
    await _seed_txn(fid, amount="222.00", category="snack", created_at=start_2026)

    y2025 = (
        await client.get(
            f"/api/v1/families/{fid}/plugins/accounting/annual-summary?year=2025"
        )
    ).json()["data"]
    y2026 = (
        await client.get(
            f"/api/v1/families/{fid}/plugins/accounting/annual-summary?year=2026"
        )
    ).json()["data"]
    dec_2025 = (
        await client.get(
            f"/api/v1/families/{fid}/plugins/accounting/summary?year=2025&month=12"
        )
    ).json()["data"]
    jan_2026 = (
        await client.get(
            f"/api/v1/families/{fid}/plugins/accounting/summary?year=2026&month=1"
        )
    ).json()["data"]

    assert Decimal(y2025["year_total"]) == Decimal("111.00")
    assert Decimal(y2025["months"][11]["total"]) == Decimal("111.00")
    assert Decimal(dec_2025["month_total"]) == Decimal("111.00")

    assert Decimal(y2026["year_total"]) == Decimal("222.00")
    assert Decimal(y2026["months"][0]["total"]) == Decimal("222.00")
    assert Decimal(jan_2026["month_total"]) == Decimal("222.00")


async def test_annual_summary_membership_and_year_validation(
    client: AsyncClient,
) -> None:
    fid = await _create_family(client)
    forbidden = await client.get(
        f"/api/v1/families/{fid}/plugins/accounting/annual-summary",
        headers=XIAOBAO,
    )
    assert forbidden.status_code == 404
    assert forbidden.json()["error"]["code"] == "FAMILY_NOT_FOUND"

    invalid = await client.get(
        f"/api/v1/families/{fid}/plugins/accounting/annual-summary?year=1800"
    )
    assert invalid.status_code == 422
