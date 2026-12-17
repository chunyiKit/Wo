"""Unit tests for pure quantitative wealth rules (valuation signals, allocation, payday plan)."""

from decimal import Decimal
from uuid import uuid4

import pytest

from app.plugins.wealth import rules
from app.plugins.wealth.models import (
    LEGACY_EXIT_BUCKET,
    SATELLITE_ISOLATED_BUCKET,
    BucketTarget,
    ValuationThresholds,
    WealthHolding,
    WealthWatchItem,
)


def _watch(**kwargs) -> WealthWatchItem:
    defaults = {
        "family_id": uuid4(),
        "code": "510300",
        "name": "沪深300ETF",
        "bucket": "cn_broad",
        "valuation_kind": "cn_index",
    }
    defaults.update(kwargs)
    return WealthWatchItem(**defaults)


def _holding(**kwargs) -> WealthHolding:
    mv = Decimal(str(kwargs.pop("market_value", "10000.00")))
    pnl = Decimal(str(kwargs.pop("holding_pnl", "0.00")))
    defaults = {
        "family_id": uuid4(),
        "name": "沪深300ETF",
        "channel": "broker",
        "share_class": "etf",
        "bucket": "cn_broad",
        "market_value": mv,
        "cost_basis": mv - pnl,
        "holding_pnl": pnl,
    }
    defaults.update(kwargs)
    return WealthHolding(**defaults)


def test_cn_index_five_level_signals() -> None:
    t = ValuationThresholds()
    redline = Decimal("2.50")

    deep = rules.evaluate_watch_signal(
        _watch(
            pe=Decimal("10.5"),
            china_10y_yield=Decimal("2.10"),
            pe_percentile_10y=Decimal("15"),
            pb_percentile_10y=Decimal("12"),
            erp_percentile_10y=Decimal("88"),
        ),
        t,
        redline,
    )
    assert deep.signal_level == "deep_green"
    assert deep.dca_multiplier == Decimal("1.50")
    assert deep.erp_pct is not None and deep.erp_pct > Decimal("7")

    light = rules.evaluate_watch_signal(
        _watch(pe_percentile_10y=Decimal("32"), pb_percentile_10y=Decimal("28")),
        t,
        redline,
    )
    assert light.signal_level == "light_green"
    assert light.dca_multiplier == Decimal("1.00")

    yellow = rules.evaluate_watch_signal(
        _watch(pe_percentile_10y=Decimal("55"), pb_percentile_10y=Decimal("50")),
        t,
        redline,
    )
    assert yellow.signal_level == "yellow"
    assert yellow.dca_multiplier == Decimal("0.50")

    orange = rules.evaluate_watch_signal(
        _watch(pe_percentile_10y=Decimal("76"), pb_percentile_10y=Decimal("74")),
        t,
        redline,
    )
    assert orange.signal_level == "orange"
    assert orange.dca_multiplier == Decimal("0.00")

    red = rules.evaluate_watch_signal(
        _watch(pe_percentile_10y=Decimal("90"), pb_percentile_10y=Decimal("86")),
        t,
        redline,
    )
    assert red.signal_level == "red"
    assert red.dca_multiplier == Decimal("0.00")


def test_qdii_premium_redline_overrides_buy() -> None:
    ev = rules.evaluate_watch_signal(
        _watch(
            code="513500",
            name="标普500ETF",
            bucket="overseas_broad",
            valuation_kind="qdii_index",
            pe_percentile_10y=Decimal("25"),
            qdii_premium_pct=Decimal("3.80"),
        ),
        ValuationThresholds(),
        Decimal("2.50"),
    )
    assert ev.signal_level == "orange"
    assert ev.dca_multiplier == Decimal("0.00")
    assert "溢价率" in ev.reason


def test_gold_ma250_deviation_signal() -> None:
    pullback = rules.evaluate_watch_signal(
        _watch(
            code="518880",
            name="黄金ETF",
            bucket="gold",
            valuation_kind="gold",
            ma250_deviation_pct=Decimal("-6.50"),
        ),
        ValuationThresholds(),
        Decimal("2.50"),
    )
    assert pullback.signal_level == "deep_green"
    assert pullback.dca_multiplier == Decimal("1.50")

    overheated = rules.evaluate_watch_signal(
        _watch(
            code="518880",
            name="黄金ETF",
            bucket="gold",
            valuation_kind="gold",
            ma250_deviation_pct=Decimal("18.20"),
        ),
        ValuationThresholds(),
        Decimal("2.50"),
    )
    assert overheated.signal_level == "orange"
    assert overheated.dca_multiplier == Decimal("0.00")


def test_penetration_warnings_and_bucket_breakdown() -> None:
    targets = [
        BucketTarget(code="fixed_income", label="稳健固收底仓", target_pct=Decimal("35"), emoji="🛡️"),
        BucketTarget(code="cn_broad", label="A股核心宽基", target_pct=Decimal("30"), emoji="📈"),
        BucketTarget(code="dividend_fcf", label="红利/现金流防御", target_pct=Decimal("15"), emoji="💵"),
        BucketTarget(code="overseas_broad", label="海外核心宽基", target_pct=Decimal("10"), emoji="🌍"),
        BucketTarget(code="gold", label="黄金避险仓", target_pct=Decimal("10"), emoji="🥇"),
    ]
    holdings = [
        _holding(name="南方红利低波50ETF联接A", channel="alipay", share_class="class_a", bucket="dividend_fcf", market_value="31327.11", holding_pnl="3002.50"),
        _holding(name="红利低波ETF易方达", code="563020", channel="broker", share_class="etf", bucket="dividend_fcf", market_value="12070.00", holding_pnl="609.00"),
        _holding(name="黄金ETF华安", code="518880", channel="broker", share_class="etf", bucket="gold", market_value="15092.00", holding_pnl="-1915.00"),
        _holding(name="天弘恒生科技ETF联接(QDII)C", channel="alipay", share_class="class_c", bucket=LEGACY_EXIT_BUCKET, market_value="19695.06", holding_pnl="-7604.94", auto_dca_active=True),
        _holding(name="老公个股", channel="broker", share_class="stock", bucket=SATELLITE_ISOLATED_BUCKET, market_value="35000.00", holding_pnl="-35000.00"),
    ]

    warnings = rules.detect_holding_warnings(holdings)
    kinds = {w.kind for w in warnings}
    assert {"duplicate", "class_c_fee", "legacy_dca_active"}.issubset(kinds)

    buckets, core_val, _, _, legacy_val, _, sat_val = rules.compute_bucket_breakdown(
        holdings, targets, Decimal("5.00"), {"cn_broad": "light_green", "gold": "light_green"}
    )
    assert core_val == Decimal("58489.11")
    assert legacy_val == Decimal("19695.06")
    assert sat_val == Decimal("35000.00")

    plan = rules.compute_payday_plan(
        monthly_surplus=Decimal("40000.00"),
        monthly_invest_ratio=Decimal("1.00"),
        safety_shortfall=Decimal("0.00"),
        buckets=buckets,
    )
    assert plan.safety_top_up == Decimal("0.00")
    assert plan.investable_amount == Decimal("40000.00")
    allocated_buckets = {a.bucket for a in plan.allocations}
    # Over-allocated dividend_fcf should not receive fresh payday money when others are under-allocated.
    assert "cn_broad" in allocated_buckets
    assert "dividend_fcf" not in allocated_buckets
    assert sum((a.suggested_amount for a in plan.allocations), Decimal("0")) == Decimal("40000.00")


def test_validate_target_allocations_sum_100() -> None:
    with pytest.raises(ValueError, match="100%"):
        rules.validate_target_allocations(
            [
                BucketTarget(code="fixed_income", label="固收", target_pct=Decimal("40")),
                BucketTarget(code="cn_broad", label="宽基", target_pct=Decimal("40")),
            ]
        )


def test_fundamental_aware_take_profit_and_stop_loss_alerts() -> None:
    # 1. Healthy core broad index in -18% drawdown -> calming drawdown_checkup, NOT stop_loss.
    healthy_dip = _holding(
        name="中证A500ETF",
        code="512050",
        bucket="cn_broad",
        market_value="8200.00",
        holding_pnl="-1800.00",
        fundamental_status="healthy",
        fundamental_note="国内宽货币延续，成分股盈利筑底",
    )
    # 2. Deteriorating legacy sector in -25% drawdown -> true danger stop_loss.
    bad_sector = _holding(
        name="有色金属ETF",
        code="512400",
        bucket=LEGACY_EXIT_BUCKET,
        market_value="7500.00",
        holding_pnl="-2500.00",
        fundamental_status="deteriorating",
        fundamental_note="周期景气下行，库存高企",
    )
    # 3. Dividend holding hitting +22% gain (>= default +20% TP) -> take_profit.
    winning_div = _holding(
        name="红利低波ETF",
        code="563020",
        bucket="dividend_fcf",
        market_value="12200.00",
        holding_pnl="2200.00",
        fundamental_status="watch",
        fundamental_note="抱团拥挤度升高",
    )

    alerts = rules.evaluate_holding_alerts(
        holdings=[healthy_dip, bad_sector, winning_div],
        watch_items=[],
        buckets=[],
    )
    by_name = {a.holding_name: a for a in alerts}
    assert by_name["中证A500ETF"].kind == "drawdown_checkup"
    assert by_name["中证A500ETF"].severity == "warning"
    assert "勿恐慌割肉" in by_name["中证A500ETF"].suggested_action

    assert by_name["有色金属ETF"].kind == "stop_loss"
    assert by_name["有色金属ETF"].severity == "danger"

    assert by_name["红利低波ETF"].kind == "take_profit"
    assert by_name["红利低波ETF"].severity == "success"


def test_qdii_premium_underwater_and_legacy_drawdown_wording() -> None:
    qdii_underwater = _holding(
        name="标普500ETF博时",
        code="513500",
        bucket="overseas_broad",
        market_value="15066.00",
        holding_pnl="-774.14",
        fundamental_status="healthy",
    )
    legacy_dip = _holding(
        name="天弘恒生科技ETF联接(QDII)C",
        bucket=LEGACY_EXIT_BUCKET,
        market_value="19695.06",
        holding_pnl="-7604.94",
        fundamental_status="healthy",
    )
    watch_sp = WealthWatchItem(
        family_id=uuid4(),
        code="513500",
        name="标普500ETF",
        bucket="overseas_broad",
        valuation_kind="qdii_index",
        qdii_premium_pct=Decimal("14.00"),
        signal_level="red",
    )
    alerts = rules.evaluate_holding_alerts(
        holdings=[qdii_underwater, legacy_dip],
        watch_items=[watch_sp],
        buckets=[],
    )
    by_name = {a.holding_name: a for a in alerts}
    # Underwater QDII with high premium must warn against buying at premium, NOT tell user to take profit.
    assert by_name["标普500ETF博时"].kind == "drawdown_checkup"
    assert "严禁场内加仓" in by_name["标普500ETF博时"].title
    # Legacy exit holding must tell user NEVER to DCA / average down.
    assert by_name["天弘恒生科技ETF联接(QDII)C"].kind == "drawdown_checkup"
    assert "严禁加仓摊平" in by_name["天弘恒生科技ETF联接(QDII)C"].suggested_action
