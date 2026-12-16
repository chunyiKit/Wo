"""Unit tests for holding screenshot JSON parsing, overlap dedup, and existing holding matching."""

from decimal import Decimal
import json
from uuid import uuid4

from app.plugins.wealth.models import LEGACY_EXIT_BUCKET, WealthHolding
from app.plugins.wealth.scanner import merge_and_dedupe_drafts, parse_holdings_json


def test_parse_broker_and_match_existing() -> None:
    fid = uuid4()
    existing = [
        WealthHolding(
            family_id=fid,
            name="黄金ETF华安",
            code="518880",
            channel="broker",
            share_class="etf",
            bucket="gold",
            market_value=Decimal("15092.00"),
            cost_basis=Decimal("17007.00"),
            holding_pnl=Decimal("-1915.00"),
        )
    ]
    raw = json.dumps(
        {
            "channel": "broker",
            "items": [
                {
                    "name": "黄金ETF华安",
                    "code": "518880",
                    "market_value": 16200.0,
                    "holding_pnl": -807.0,
                    "shares": 2000,
                    "unit_cost": 8.504,
                    "current_price": 8.100,
                },
                {
                    "name": "沪深300ETF华泰柏瑞",
                    "code": "510300",
                    "market_value": 20000.0,
                    "holding_pnl": 500.0,
                },
            ],
        },
        ensure_ascii=False,
    )
    drafts = parse_holdings_json(raw, existing_holdings=existing)
    assert len(drafts) == 2

    gold = drafts[0]
    assert gold.matched_holding_id == existing[0].id
    assert gold.previous_market_value == Decimal("15092.00")
    assert gold.bucket == "gold"

    hs300 = drafts[1]
    assert hs300.matched_holding_id is None
    assert hs300.bucket == "cn_broad"
    assert hs300.share_class == "etf"


def test_dedupe_overlapping_alipay_screenshots() -> None:
    shot1 = json.dumps(
        {
            "channel": "alipay",
            "items": [
                {
                    "name": "广发电力公用事业ETF联接A",
                    "code": None,
                    "market_value": 12120.77,
                    "holding_pnl": -519.23,
                    "auto_dca_active": True,
                },
                {
                    "name": "天弘中证工业有色金属主题ETF...",
                    "code": None,
                    "market_value": 4860.42,
                    "holding_pnl": -1359.57,
                },
                {
                    "name": "天弘恒生科技ETF联接(QDII)C",
                    "code": None,
                    "market_value": 19695.06,
                    "holding_pnl": -7604.94,
                },
            ],
        },
        ensure_ascii=False,
    )
    shot2 = json.dumps(
        {
            "channel": "alipay",
            "items": [
                {
                    "name": "南方红利低波50ETF联接A",
                    "code": None,
                    "market_value": 31327.11,
                    "holding_pnl": 3002.50,
                },
                {
                    "name": "广发电力公用事业ETF联接A",
                    "code": None,
                    "market_value": 12120.77,
                    "holding_pnl": -519.23,
                },
                {
                    "name": "天弘中证工业有色金属主题ETF联接A",
                    "code": None,
                    "market_value": 4860.42,
                    "holding_pnl": -1359.57,
                },
            ],
        },
        ensure_ascii=False,
    )
    b1 = parse_holdings_json(shot1)
    b2 = parse_holdings_json(shot2)
    merged = merge_and_dedupe_drafts([b1, b2])

    assert len(merged) == 4
    by_name = {m.name: m for m in merged}
    # The fuller non-truncated name should win dedup.
    assert "天弘中证工业有色金属主题ETF联接A" in by_name
    assert by_name["天弘恒生科技ETF联接(QDII)C"].share_class == "class_c"
    assert by_name["天弘恒生科技ETF联接(QDII)C"].bucket == LEGACY_EXIT_BUCKET
    assert by_name["南方红利低波50ETF联接A"].bucket == "dividend_fcf"
