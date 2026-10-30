"""订阅迁移回归：并发记账、编辑去重与北京时间口径，不调用线上服务。"""

import asyncio
from datetime import date, timedelta
from uuid import UUID

import pytest
from sqlalchemy import delete
from sqlmodel import select

from app.core.database import async_session_maker
from app.models.family import Family
from app.models.plugin import InstalledPlugin
from app.plugins.accounting.models import Transaction
from app.plugins.subscription import reminders, service
from app.plugins.subscription.models import Subscription


@pytest.fixture
async def case(client):
    fid = (await client.post("/api/v1/families", json={"name": "订阅迁移测试"})).json()["data"][
        "id"
    ]
    async with async_session_maker() as session:
        session.add(
            InstalledPlugin(family_id=UUID(fid), plugin_id="accounting", col=0, row=0, cw=2, ch=2)
        )
        await session.commit()
    try:
        yield client, UUID(fid), f"/api/v1/families/{fid}/plugins/subscription/subscriptions"
    finally:
        async with async_session_maker() as session:
            await session.execute(delete(Family).where(Family.id == UUID(fid)))
            await session.commit()


async def create(case, **overrides):
    client, _, url = case
    r = await client.post(
        url,
        json={
            "name": "验收订阅",
            "amount": "0.01",
            "next_due": date.today().isoformat(),
            **overrides,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


async def scan(case):
    async with async_session_maker() as session:
        return await reminders.check_due_subscriptions(
            session, today=date.today(), family_id=case[1]
        )


async def test_concurrent_scans_record_one_charge(case, monkeypatch):
    await create(case)
    original = reminders._record_to_accounting

    async def delayed(session, sub):
        await asyncio.sleep(0.03)
        await original(session, sub)

    monkeypatch.setattr(reminders, "_record_to_accounting", delayed)
    assert sum(await asyncio.gather(scan(case), scan(case))) == 1
    async with async_session_maker() as session:
        txns = list(
            (
                await session.execute(select(Transaction).where(Transaction.family_id == case[1]))
            ).scalars()
        )
        assert len(txns) == 1
        assert str(txns[0].amount) == "0.01"


async def test_same_date_edit_does_not_repeat_due_notification(case):
    due = (date.today() + timedelta(days=2)).isoformat()
    row = await create(case, next_due=due)
    assert await scan(case) == 1
    r = await case[0].put(
        case[2] + "/" + row["id"], json={"name": "仅修改名称", "next_due": due, "note": "编辑备注"}
    )
    assert r.status_code == 200, r.text
    assert await scan(case) == 0


def test_days_until_uses_beijing_date(monkeypatch):
    monkeypatch.setattr(service, "local_today", lambda: date(2027, 1, 1), raising=False)
    row = Subscription(
        family_id=UUID(int=1), name="跨日订阅", amount="1", next_due=date(2027, 1, 2)
    )
    assert service.build_read(row).days_until == 1
