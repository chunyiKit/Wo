"""退休迁移回归：并发结算只能更新一次，倒数与结算使用同一天。"""

import asyncio
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import delete
from sqlmodel import select

from app.core.database import async_session_maker
from app.models.family import Family
from app.models.plugin import InstalledPlugin
from app.plugins.accounting.models import Transaction
from app.plugins.retirement import reminders, service
from app.plugins.retirement.models import RetireAccount, RetireDebt, RetireLedger, RetirePlan

NOW = datetime(2026, 10, 30, 4, tzinfo=UTC)
OLD = datetime(2025, 1, 1, tzinfo=UTC)


@pytest.fixture
async def case(client):
    fid = UUID(
        (await client.post("/api/v1/families", json={"name": "退休迁移回归"})).json()["data"]["id"]
    )
    async with async_session_maker() as s:
        for plugin in ["retirement", "accounting"]:
            s.add(InstalledPlugin(family_id=fid, plugin_id=plugin, col=0, row=0, cw=2, ch=2))
        acc = RetireAccount(
            family_id=fid,
            name="验收存款",
            balance=Decimal("100"),
            monthly_income=Decimal("10"),
            income_day=1,
            created_at=OLD,
        )
        s.add(acc)
        await s.flush()
        s.add(
            RetireDebt(
                family_id=fid,
                name="验收月供",
                balance=Decimal("5"),
                monthly_payment=Decimal("1"),
                payment_day=1,
                from_account_id=acc.id,
                created_at=OLD,
            )
        )
        s.add(
            Transaction(
                family_id=fid,
                amount=Decimal("2"),
                category="subscription",
                created_at=datetime(2026, 9, 10, tzinfo=UTC),
            )
        )
        s.add(RetirePlan(family_id=fid, retire_date=date(2027, 1, 2)))
        await s.commit()
    try:
        yield fid, acc.id
    finally:
        async with async_session_maker() as s:
            await s.execute(delete(Family).where(Family.id == fid))
            await s.commit()


async def test_concurrent_income_debt_and_expense_apply_once(case, monkeypatch):
    original = reminders._credit_incomes

    async def delayed(*args):
        await asyncio.sleep(0.03)
        return await original(*args)

    monkeypatch.setattr(reminders, "_credit_incomes", delayed)

    async def scan():
        async with async_session_maker() as s:
            return await reminders.check_retirement(s, now=NOW, family_id=case[0])

    assert sum(await asyncio.gather(scan(), scan())) == 3
    assert await scan() == 0
    async with async_session_maker() as s:
        acc = await s.get(RetireAccount, case[1])
        assert acc.balance == Decimal("107")
        rows = list(
            (
                await s.execute(select(RetireLedger).where(RetireLedger.family_id == case[0]))
            ).scalars()
        )
        assert sorted(r.kind for r in rows) == ["debt_payment", "expense_settle", "income"]
        debt = (
            await s.execute(select(RetireDebt).where(RetireDebt.family_id == case[0]))
        ).scalar_one()
        assert debt.balance == Decimal("4")


async def test_dashboard_uses_beijing_day(case, monkeypatch):
    monkeypatch.setattr(service, "local_today", lambda: date(2027, 1, 1), raising=False)
    async with async_session_maker() as s:
        dash = await service.compute_dashboard(s, case[0])
        assert dash.days_to_retire == 1
