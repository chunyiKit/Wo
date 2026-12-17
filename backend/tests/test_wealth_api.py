"""End-to-end API tests for the 家庭理财 (wealth) plugin."""

import uuid
from decimal import Decimal

from httpx import AsyncClient

from app.core.config import settings

BASE = "/api/v1/families/{fid}/plugins/wealth"
RETIRE_BASE = "/api/v1/families/{fid}/plugins/retirement"
ACCT_BASE = "/api/v1/families/{fid}/plugins/accounting"


async def _create_family(client: AsyncClient) -> str:
    resp = await client.post("/api/v1/families", json={"name": f"理财测试-{uuid.uuid4().hex[:6]}"})
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]["id"]


async def test_config_and_default_watchlist(client: AsyncClient) -> None:
    fid = await _create_family(client)

    cfg_resp = await client.get(BASE.format(fid=fid) + "/config")
    assert cfg_resp.status_code == 200, cfg_resp.text
    cfg = cfg_resp.json()["data"]
    assert len(cfg["target_allocations"]) == 5
    assert Decimal(str(cfg["emergency_fund_target"])) == Decimal("200000.00")

    # Rejects target allocations whose sum != 100.
    bad = await client.put(
        BASE.format(fid=fid) + "/config",
        json={
            "target_allocations": [
                {"code": "fixed_income", "label": "固收", "target_pct": 40, "emoji": "🛡️"},
                {"code": "cn_broad", "label": "宽基", "target_pct": 40, "emoji": "📈"},
            ]
        },
    )
    assert bad.status_code == 422

    # Allows editing custom percentages summing to 100.
    ok_resp = await client.put(
        BASE.format(fid=fid) + "/config",
        json={
            "emergency_fund_target": "220000",
            "living_expense_months": 6,
            "target_allocations": [
                {"code": "fixed_income", "label": "稳健固收", "target_pct": 30, "emoji": "🛡️"},
                {"code": "cn_broad", "label": "A股宽基", "target_pct": 35, "emoji": "📈"},
                {"code": "dividend_fcf", "label": "红利现金流", "target_pct": 15, "emoji": "💵"},
                {"code": "overseas_broad", "label": "海外宽基", "target_pct": 10, "emoji": "🌍"},
                {"code": "gold", "label": "黄金", "target_pct": 10, "emoji": "🥇"},
            ],
        },
    )
    assert ok_resp.status_code == 200, ok_resp.text
    assert Decimal(str(ok_resp.json()["data"]["emergency_fund_target"])) == Decimal("220000.00")

    wl_resp = await client.get(BASE.format(fid=fid) + "/watchlist")
    assert wl_resp.status_code == 200
    codes = {item["code"] for item in wl_resp.json()["data"]}
    assert {"510300", "512050", "563020", "159201", "513500", "518880"}.issubset(codes)


async def test_holdings_batch_upsert_and_cross_plugin_dashboard(client: AsyncClient) -> None:
    fid = await _create_family(client)

    # Seed accounting budget (7,000/month) + retirement account (47,000 income, 420,000 deposit).
    await client.put(ACCT_BASE.format(fid=fid) + "/budget", json={"monthly_amount": "7000"})
    await client.post(
        RETIRE_BASE.format(fid=fid) + "/accounts",
        json={
            "name": "家庭主卡",
            "kind": "deposit",
            "emoji": "🏦",
            "balance": "420000",
            "monthly_income": "47000",
            "income_day": 10,
        },
    )

    # Batch upsert initial holdings (create).
    batch1 = await client.post(
        BASE.format(fid=fid) + "/holdings/batch-upsert",
        json={
            "items": [
                {
                    "name": "黄金ETF华安",
                    "code": "518880",
                    "channel": "broker",
                    "share_class": "etf",
                    "bucket": "gold",
                    "market_value": "15092.00",
                    "holding_pnl": "-1915.00",
                },
                {
                    "name": "天弘恒生科技ETF联接(QDII)C",
                    "channel": "alipay",
                    "share_class": "class_c",
                    "bucket": "legacy_exit",
                    "market_value": "19695.06",
                    "holding_pnl": "-7604.94",
                },
            ]
        },
    )
    assert batch1.status_code == 200, batch1.text
    b1 = batch1.json()["data"]
    assert b1["created"] == 2
    assert b1["updated"] == 0
    gold_id = next(h["id"] for h in b1["holdings"] if h["code"] == "518880")

    # Batch upsert update existing gold holding.
    batch2 = await client.post(
        BASE.format(fid=fid) + "/holdings/batch-upsert",
        json={
            "items": [
                {
                    "matched_holding_id": gold_id,
                    "name": "黄金ETF华安",
                    "code": "518880",
                    "channel": "broker",
                    "share_class": "etf",
                    "bucket": "gold",
                    "market_value": "16000.00",
                    "holding_pnl": "-1007.00",
                }
            ]
        },
    )
    assert batch2.status_code == 200, batch2.text
    assert batch2.json()["data"]["updated"] == 1

    dash_resp = await client.get(BASE.format(fid=fid) + "/dashboard")
    assert dash_resp.status_code == 200, dash_resp.text
    dash = dash_resp.json()["data"]
    assert Decimal(str(dash["safety_cushion_target"])) == Decimal("242000.00")
    assert dash["safety_cushion_covered"] is True
    assert Decimal(str(dash["monthly_surplus"])) == Decimal("40000.00")
    assert Decimal(str(dash["core_total_value"])) == Decimal("16000.00")
    assert Decimal(str(dash["legacy_exit_value"])) == Decimal("19695.06")
    assert any(w["kind"] == "class_c_fee" for w in dash["warnings"])


async def test_agent_token_sync_and_decisions(client: AsyncClient, monkeypatch) -> None:
    fid = await _create_family(client)
    monkeypatch.setattr(settings, "wealth_agent_token", "secret-agent-token")

    # Wrong token → 401.
    unauth = await client.get(
        BASE.format(fid=fid) + "/agent/snapshot",
        headers={"X-Wealth-Agent-Token": "wrong"},
    )
    assert unauth.status_code == 401

    # Valid token → snapshot + push metrics + push briefing.
    snap = await client.get(
        BASE.format(fid=fid) + "/agent/snapshot",
        headers={"X-Wealth-Agent-Token": "secret-agent-token"},
    )
    assert snap.status_code == 200, snap.text

    metrics = await client.post(
        BASE.format(fid=fid) + "/agent/watchlist-metrics",
        headers={"X-Wealth-Agent-Token": "secret-agent-token"},
        json={
            "items": [
                {
                    "code": "510300",
                    "pe": "11.2",
                    "pe_percentile_10y": "18.5",
                    "pb_percentile_10y": "15.0",
                    "china_10y_yield": "1.90",
                    "erp_percentile_10y": "86.0",
                }
            ]
        },
    )
    assert metrics.status_code == 200, metrics.text
    assert metrics.json()["data"][0]["signal_level"] == "deep_green"

    brief = await client.post(
        BASE.format(fid=fid) + "/agent/briefings",
        headers={"X-Wealth-Agent-Token": "secret-agent-token"},
        json={
            "period_label": "2026-W51",
            "title": "沪深300进入深绿低估区，发薪日优先建仓宽基",
            "market_temperature": "deep_green",
            "summary": "国内货币宽松预期升温，沪深300十年估值处于低位，建议4万结余优先分配A股核心宽基。",
            "news_highlights": [
                {
                    "category": "宏观政策",
                    "headline": "央行表态保持流动性合理充裕",
                    "impact": "利好宽基估值修复与股债性价比提升",
                    "source": "央行官网",
                }
            ],
            "action_items": [
                {
                    "bucket": "cn_broad",
                    "action": "分批建仓沪深300",
                    "amount_hint": "¥20,000",
                    "reason": "10年估值分位18.5%且ERP高性价比",
                    "priority": "high",
                }
            ],
            "model_name": "Gemini 4 Neon",
            "source": "antigravity_agent",
            "notify": False,
        },
    )
    assert brief.status_code == 201, brief.text
    brief_id = brief.json()["data"]["id"]

    dec = await client.post(
        BASE.format(fid=fid) + "/decisions",
        json={
            "briefing_id": brief_id,
            "action_type": "dca",
            "target_name": "沪深300ETF (510300)",
            "amount": "20000",
            "rationale": "按2026-W51简报深绿信号分批买入第一档",
            "snapshot_signal": "deep_green",
        },
    )
    assert dec.status_code == 201, dec.text
    assert dec.json()["data"]["briefing_id"] == brief_id

    # Agent trade recording: first buy creates holding + auto decision linked to latest briefing.
    t1 = await client.post(
        BASE.format(fid=fid) + "/agent/trades",
        headers={"X-Wealth-Agent-Token": "secret-agent-token"},
        json={
            "action_type": "dca",
            "code": "512050",
            "name": "中证A500ETF华夏",
            "channel": "broker",
            "share_class": "etf",
            "bucket": "cn_broad",
            "amount": "5000",
            "shares_delta": "4800",
            "price": "1.0417",
            "rationale": "温和慢建第一笔试水底仓",
            "fundamental_status": "healthy",
            "fundamental_note": "行业均衡核心龙头，国内货币偏松",
        },
    )
    assert t1.status_code == 201, t1.text
    t1_data = t1.json()["data"]
    assert t1_data["created_holding"] is True
    assert t1_data["decision"]["briefing_id"] == brief_id
    holding_id = t1_data["holding"]["id"]

    # Second buy merges weighted cost & shares and appends another decision log.
    t2 = await client.post(
        BASE.format(fid=fid) + "/agent/trades",
        headers={"X-Wealth-Agent-Token": "secret-agent-token"},
        json={
            "action_type": "dca",
            "code": "512050",
            "name": "中证A500ETF华夏",
            "channel": "broker",
            "share_class": "etf",
            "bucket": "cn_broad",
            "amount": "5000",
            "shares_delta": "5000",
            "price": "1.0000",
            "rationale": "第二笔慢定投",
        },
    )
    assert t2.status_code == 201, t2.text
    assert t2.json()["data"]["created_holding"] is False
    assert Decimal(str(t2.json()["data"]["holding"]["cost_basis"])) == Decimal("10000.00")
    assert Decimal(str(t2.json()["data"]["holding"]["shares"])) == Decimal("9800.0000")

    # Agent fundamentals patch + holding fix.
    fix = await client.post(
        BASE.format(fid=fid) + "/agent/holdings-fix",
        headers={"X-Wealth-Agent-Token": "secret-agent-token"},
        json={"items": [{"holding_id": holding_id, "market_value": "7800.00", "holding_pnl": "-2200.00"}]},
    )
    assert fix.status_code == 200, fix.text

    fund = await client.post(
        BASE.format(fid=fid) + "/agent/fundamentals",
        headers={"X-Wealth-Agent-Token": "secret-agent-token"},
        json={
            "items": [
                {
                    "code": "512050",
                    "fundamental_status": "healthy",
                    "fundamental_note": "国内宽松周期下盈利底确立，基本面稳健",
                }
            ]
        },
    )
    assert fund.status_code == 200, fund.text
    dash = (await client.get(BASE.format(fid=fid) + "/dashboard")).json()["data"]
    assert any(a["kind"] == "drawdown_checkup" and a["holding_name"] == "中证A500ETF华夏" for a in dash["holding_alerts"])
