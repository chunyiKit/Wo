"""Pure-Python quantitative rules engine for the 家庭理财 (wealth) plugin.

Zero database or network side effects — every calculation operates on Decimals
and plain models so it is fast, auditable, and 100% deterministic in tests.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.plugins.wealth.models import (
    LEGACY_EXIT_BUCKET,
    SATELLITE_ISOLATED_BUCKET,
    SPECIAL_BUCKETS,
    BucketBreakdownRead,
    BucketTarget,
    HoldingAlertRead,
    HoldingWarningRead,
    PaydayAllocationItem,
    PaydayPlanRead,
    ValuationThresholds,
    WealthHolding,
    WealthWatchItem,
)

_ZERO = Decimal("0")
_CENT = Decimal("0.01")
_HUNDRED = Decimal("100")

# Severity ordering used to aggregate a bucket's / market's overall temperature.
_SIGNAL_RANK: dict[str, int] = {
    "deep_green": 1,
    "light_green": 2,
    "neutral": 3,
    "yellow": 4,
    "orange": 5,
    "red": 6,
}

# Signal weight when splitting monthly surplus across under-allocated buckets.
_SIGNAL_PAYDAY_WEIGHT: dict[str, Decimal] = {
    "deep_green": Decimal("1.50"),
    "light_green": Decimal("1.10"),
    "neutral": Decimal("1.00"),
    "yellow": Decimal("0.60"),
    "orange": Decimal("0.00"),
    "red": Decimal("0.00"),
}

# Theme keywords for detecting cross-channel duplicate holdings (e.g., 3 red
# dividend ETFs or 2 Hang Seng Tech ETFs across broker & Alipay).
_DUPLICATE_THEME_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("红利低波", ("红利低波",)),
    ("自由现金流", ("自由现金流", "现金流etf")),
    ("恒生科技", ("恒生科技",)),
    ("有色金属", ("有色金属", "工业有色")),
    ("沪深300", ("沪深300",)),
    ("中证A500", ("中证a500", "a500")),
    ("标普500", ("标普500",)),
    ("纳斯达克100", ("纳指", "纳斯达克")),
    ("黄金", ("黄金etf", "黄金联接", "黄金基金")),
)


@dataclass(frozen=True)
class SignalEvaluation:
    signal_level: str
    dca_multiplier: Decimal
    reason: str
    erp_pct: Decimal | None = None


def _q2(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def validate_target_allocations(targets: list[BucketTarget]) -> list[dict[str, Any]]:
    """Validate that core asset buckets have unique non-reserved codes and sum to 100%."""
    if not targets:
        raise ValueError("至少需要配置一个核心资产大类")

    seen: set[str] = set()
    total = _ZERO
    normalized: list[dict[str, Any]] = []
    for item in targets:
        code = item.code.strip()
        if not code:
            raise ValueError("资产大类代码不能为空")
        if code in SPECIAL_BUCKETS:
            raise ValueError(f"「{code}」为系统保留分组，不能作为核心配置比例")
        if code in seen:
            raise ValueError(f"资产大类代码重复：{code}")
        seen.add(code)
        pct = _q2(item.target_pct)
        if pct < _ZERO or pct > _HUNDRED:
            raise ValueError(f"「{item.label}」比例必须在 0% ~ 100% 之间")
        total += pct
        normalized.append(
            {
                "code": code,
                "label": item.label.strip(),
                "target_pct": float(pct),
                "emoji": item.emoji.strip() or "📦",
            }
        )

    if abs(total - _HUNDRED) > Decimal("0.01"):
        raise ValueError(f"核心资产目标比例之和必须等于 100%（当前合计 {total}%）")
    return normalized


def validate_valuation_thresholds(t: ValuationThresholds) -> dict[str, int]:
    """Ensure the 5-level valuation cutoffs are strictly ascending."""
    if not (t.deep_green_max < t.light_green_max < t.yellow_max < t.orange_max):
        raise ValueError("估值分位阈值必须严格递增（深绿 < 浅绿 < 黄色 < 橙色）")
    return t.model_dump()


def compute_erp(pe: Decimal | None, china_10y_yield: Decimal | None) -> Decimal | None:
    """Equity Risk Premium (%) = (100 / PE) - 10Y Treasury Yield (%)."""
    if pe is None or pe <= _ZERO or china_10y_yield is None:
        return None
    return _q2((_HUNDRED / pe) - china_10y_yield)


def _composite_percentile(
    pe_pct: Decimal | None,
    pb_pct: Decimal | None,
) -> Decimal | None:
    if pe_pct is not None and pb_pct is not None:
        return _q2((pe_pct + pb_pct) / Decimal("2"))
    return pe_pct if pe_pct is not None else pb_pct


def evaluate_watch_signal(
    item: WealthWatchItem,
    thresholds: ValuationThresholds,
    qdii_max_premium_pct: Decimal,
) -> SignalEvaluation:
    """Evaluate 5-level traffic light & DCA multiplier for one watchlist item."""
    erp_pct = compute_erp(item.pe, item.china_10y_yield)
    if erp_pct is None:
        erp_pct = item.erp_pct

    # 1. Overseas QDII premium redline ALWAYS overrides buy enthusiasm first.
    if (
        item.valuation_kind == "qdii_index"
        and item.qdii_premium_pct is not None
        and item.qdii_premium_pct > qdii_max_premium_pct
    ):
        severe = item.qdii_premium_pct >= qdii_max_premium_pct * Decimal("2")
        level = "red" if severe else "orange"
        return SignalEvaluation(
            signal_level=level,
            dca_multiplier=Decimal("0.00"),
            reason=(
                f"场内溢价率 {item.qdii_premium_pct:.2f}% 超过红线 {qdii_max_premium_pct:.2f}%，"
                "严禁场内追高，等待溢价回落或改场外限额小额定投"
            ),
            erp_pct=erp_pct,
        )

    # 2. Gold: evaluated by 250-day MA deviation (never PE).
    if item.valuation_kind == "gold":
        ma_dev = item.ma250_deviation_pct
        if ma_dev is None:
            return SignalEvaluation(
                signal_level="neutral",
                dca_multiplier=Decimal("0.50"),
                reason="暂缺年线乖离数据，建议按避险配置小额分批慢补",
                erp_pct=None,
            )
        if ma_dev <= Decimal("-5"):
            return SignalEvaluation(
                signal_level="deep_green",
                dca_multiplier=Decimal("1.50"),
                reason=f"跌破年线 {ma_dev:.1f}%，回踩充分，可分批增补黄金避险仓",
                erp_pct=None,
            )
        if ma_dev <= Decimal("5"):
            return SignalEvaluation(
                signal_level="light_green",
                dca_multiplier=Decimal("1.00"),
                reason=f"年线乖离 {ma_dev:+.1f}% 处于健康均值附近，适合按计划定投补齐仓位",
                erp_pct=None,
            )
        if ma_dev <= Decimal("15"):
            return SignalEvaluation(
                signal_level="yellow",
                dca_multiplier=Decimal("0.50"),
                reason=f"高于年线 {ma_dev:+.1f}%，趋势偏强，放缓买入节奏防短期回撤",
                erp_pct=None,
            )
        return SignalEvaluation(
            signal_level="orange",
            dca_multiplier=Decimal("0.00"),
            reason=f"高于年线 {ma_dev:+.1f}% 短期过热，暂停追高，等待回调企稳",
            erp_pct=None,
        )

    # 3. Legacy sector ETFs: never encourage adding new money; signal exit window.
    if item.valuation_kind == "legacy_sector" or item.bucket == LEGACY_EXIT_BUCKET:
        comp = _composite_percentile(item.pe_percentile_10y, item.pb_percentile_10y)
        ma_dev = item.ma250_deviation_pct
        if (comp is not None and comp >= Decimal("60")) or (
            ma_dev is not None and ma_dev >= Decimal("10")
        ):
            return SignalEvaluation(
                signal_level="orange",
                dca_multiplier=Decimal("0.00"),
                reason="旧仓处于估值修复/反弹窗口，建议按计划分批减仓置换至核心宽基",
                erp_pct=erp_pct,
            )
        return SignalEvaluation(
            signal_level="neutral",
            dca_multiplier=Decimal("0.00"),
            reason="旧仓过渡观察中：严禁补仓摊平，耐心等待反弹修复窗口分批退出",
            erp_pct=erp_pct,
        )

    # 4. Equity & dividend indices: 5-level valuation percentile + ERP + MA250 fallback.
    comp = _composite_percentile(item.pe_percentile_10y, item.pb_percentile_10y)
    if comp is not None:
        deep_max = Decimal(thresholds.deep_green_max)
        light_max = Decimal(thresholds.light_green_max)
        yellow_max = Decimal(thresholds.yellow_max)
        orange_max = Decimal(thresholds.orange_max)
        erp_high = Decimal(thresholds.erp_high_min)

        if comp < deep_max:
            erp_confirmed = (
                item.erp_percentile_10y is None or item.erp_percentile_10y >= erp_high
            )
            if erp_confirmed:
                extra = f"，ERP {erp_pct:.2f}%" if erp_pct is not None else ""
                return SignalEvaluation(
                    signal_level="deep_green",
                    dca_multiplier=Decimal("1.50"),
                    reason=f"10年综合估值分位 {comp:.1f}% 极度低估{extra}，建议 1.5x 加速定投并按阶梯动用存量子弹",
                    erp_pct=erp_pct,
                )
            return SignalEvaluation(
                signal_level="light_green",
                dca_multiplier=Decimal("1.20"),
                reason=f"估值分位 {comp:.1f}% 偏低（ERP 分位尚未达极值），建议 1.2x 稳步分批定投",
                erp_pct=erp_pct,
            )

        if comp < light_max:
            spread_hint = ""
            if (
                item.valuation_kind == "dividend_index"
                and item.dividend_yield is not None
                and item.china_10y_yield is not None
            ):
                spread = item.dividend_yield - item.china_10y_yield
                spread_hint = f"，股息较国债利差 {spread:+.2f}%"
            return SignalEvaluation(
                signal_level="light_green",
                dca_multiplier=Decimal("1.00"),
                reason=f"10年估值分位 {comp:.1f}% 处于低估区间{spread_hint}，建议标准 1.0x 定投",
                erp_pct=erp_pct,
            )

        if comp < yellow_max:
            return SignalEvaluation(
                signal_level="yellow",
                dca_multiplier=Decimal("0.50"),
                reason=f"10年估值分位 {comp:.1f}% 处于合理区间，建议减半 0.5x 定投，多余结余先存固收蓄水",
                erp_pct=erp_pct,
            )

        if comp < orange_max:
            return SignalEvaluation(
                signal_level="orange",
                dca_multiplier=Decimal("0.00"),
                reason=f"10年估值分位 {comp:.1f}% 偏高估，暂停新增买入并关注分批止盈点",
                erp_pct=erp_pct,
            )

        return SignalEvaluation(
            signal_level="red",
            dca_multiplier=Decimal("0.00"),
            reason=f"10年估值分位 {comp:.1f}% 进入高估狂热区，启动阶梯止盈（先卖 1/3 落袋转固收）",
            erp_pct=erp_pct,
        )

    # Fallback when historical PE/PB percentile hasn't been synced yet: use MA250.
    ma_dev = item.ma250_deviation_pct
    if ma_dev is not None:
        if ma_dev <= Decimal("-10"):
            return SignalEvaluation(
                signal_level="light_green",
                dca_multiplier=Decimal("1.20"),
                reason=f"低于 250 日年线 {ma_dev:.1f}%（待补充10年估值分位），偏低区间可稳步定投",
                erp_pct=erp_pct,
            )
        if ma_dev <= Decimal("10"):
            return SignalEvaluation(
                signal_level="yellow",
                dca_multiplier=Decimal("0.80"),
                reason=f"距 250 日年线 {ma_dev:+.1f}%（待补充10年估值分位），按计划平稳定投",
                erp_pct=erp_pct,
            )
        return SignalEvaluation(
            signal_level="orange",
            dca_multiplier=Decimal("0.00"),
            reason=f"高于 250 日年线 {ma_dev:+.1f}%（待补充10年估值分位），短期偏热暂缓加仓",
            erp_pct=erp_pct,
        )

    return SignalEvaluation(
        signal_level="neutral",
        dca_multiplier=Decimal("1.00"),
        reason="尚未同步最新行情与历史估值分位，请点击刷新或由 AI 同步指标",
        erp_pct=erp_pct,
    )


def _detect_theme(name: str) -> str | None:
    lowered = name.lower()
    for theme, keywords in _DUPLICATE_THEME_RULES:
        if any(kw in lowered for kw in keywords):
            return theme
    return None


def detect_holding_warnings(holdings: list[WealthHolding]) -> list[HoldingWarningRead]:
    """Identify structural portfolio hygiene issues (duplicates, C-class fees, legacy DCA)."""
    warnings: list[HoldingWarningRead] = []

    theme_groups: dict[str, list[WealthHolding]] = defaultdict(list)
    for h in holdings:
        if h.bucket == SATELLITE_ISOLATED_BUCKET:
            continue
        theme = _detect_theme(h.name)
        if theme:
            theme_groups[theme].append(h)

    for theme, items in theme_groups.items():
        if len(items) >= 2:
            total_val = sum((i.market_value for i in items), _ZERO)
            channels = "、".join(sorted({i.channel for i in items}))
            warnings.append(
                HoldingWarningRead(
                    kind="duplicate",
                    severity="info",
                    title=f"「{theme}」多头重复持有（{len(items)} 只）",
                    detail=(
                        f"分散在 {len(items)} 个持仓（渠道：{channels}），合并市值 ¥{total_val:,.0f}。"
                        "建议后续逢调仓逐步归并至 1 只低费率场内 ETF，便于看清真实仓位。"
                    ),
                )
            )

    for h in holdings:
        if h.share_class == "class_c" and h.market_value > _ZERO:
            warnings.append(
                HoldingWarningRead(
                    kind="class_c_fee",
                    severity="warning",
                    title=f"「{h.name}」为 C 类份额，长期持有费率偏高",
                    detail=(
                        "C 类基金按日计提销售服务费，适合短线而非长期家庭配置。"
                        "建议反弹减仓时优先清理，改用场内低费率 ETF 替代。"
                    ),
                )
            )
        if h.bucket == LEGACY_EXIT_BUCKET and h.auto_dca_active:
            warnings.append(
                HoldingWarningRead(
                    kind="legacy_dca_active",
                    severity="warning",
                    title=f"旧仓「{h.name}」仍标记为定投中",
                    detail="该标的位于「旧仓过渡清理区」，请确认已在券商/支付宝暂停自动定投，避免继续摊平。",
                )
            )

    return warnings


def aggregate_bucket_signals(
    watch_items: list[WealthWatchItem],
) -> dict[str, str]:
    """Derive one representative traffic-light signal per asset bucket."""
    grouped: dict[str, list[str]] = defaultdict(list)
    for w in watch_items:
        grouped[w.bucket].append(w.signal_level)

    result: dict[str, str] = {}
    for bucket, levels in grouped.items():
        # Conservative: if any item in the bucket is red/orange, reflect the caution;
        # otherwise take the most attractive buy signal.
        if "red" in levels:
            result[bucket] = "red"
        elif "orange" in levels and "deep_green" not in levels and "light_green" not in levels:
            result[bucket] = "orange"
        else:
            best = min(levels, key=lambda lv: _SIGNAL_RANK.get(lv, 3))
            result[bucket] = best
    return result


def aggregate_market_temperature(
    watch_items: list[WealthWatchItem],
    core_bucket_codes: set[str],
) -> str:
    """Compute overall market temperature from core equity/broad-index watchlist items."""
    core_ranks: list[int] = []
    for w in watch_items:
        if w.bucket in core_bucket_codes and w.valuation_kind in (
            "cn_index",
            "dividend_index",
            "qdii_index",
        ):
            if w.signal_level != "neutral":
                core_ranks.append(_SIGNAL_RANK.get(w.signal_level, 3))
    if not core_ranks:
        return "neutral"
    avg = sum(core_ranks) / len(core_ranks)
    if avg <= 1.5:
        return "deep_green"
    if avg <= 2.5:
        return "light_green"
    if avg <= 4.2:
        return "yellow"
    if avg <= 5.2:
        return "orange"
    return "red"


def compute_bucket_breakdown(
    holdings: list[WealthHolding],
    targets: list[BucketTarget],
    drift_threshold_pct: Decimal,
    bucket_signals: dict[str, str],
) -> tuple[list[BucketBreakdownRead], Decimal, Decimal, Decimal, Decimal, Decimal, Decimal]:
    """Penetrate holdings into core buckets + legacy exit + isolated satellite totals."""
    core_codes = {t.code for t in targets}
    val_by_bucket: dict[str, Decimal] = defaultdict(lambda: _ZERO)
    pnl_by_bucket: dict[str, Decimal] = defaultdict(lambda: _ZERO)
    cnt_by_bucket: dict[str, int] = defaultdict(int)

    core_total_val = _ZERO
    core_total_cost = _ZERO
    core_total_pnl = _ZERO
    legacy_val = _ZERO
    legacy_pnl = _ZERO
    sat_val = _ZERO
    sat_pnl = _ZERO

    for h in holdings:
        if h.bucket == LEGACY_EXIT_BUCKET:
            legacy_val += h.market_value
            legacy_pnl += h.holding_pnl
        elif h.bucket == SATELLITE_ISOLATED_BUCKET:
            sat_val += h.market_value
            sat_pnl += h.holding_pnl
        else:
            # Any holding whose bucket isn't special counts toward the core pool
            # (if a custom bucket was removed later, fold into core total safely).
            core_total_val += h.market_value
            core_total_cost += h.cost_basis
            core_total_pnl += h.holding_pnl
            if h.bucket in core_codes:
                val_by_bucket[h.bucket] += h.market_value
                pnl_by_bucket[h.bucket] += h.holding_pnl
                cnt_by_bucket[h.bucket] += 1

    breakdowns: list[BucketBreakdownRead] = []
    for t in targets:
        actual_val = _q2(val_by_bucket[t.code])
        actual_pct = (
            _q2(actual_val / core_total_val * _HUNDRED) if core_total_val > _ZERO else _ZERO
        )
        drift = _q2(actual_pct - t.target_pct)
        needs_rebalance = core_total_val > _ZERO and abs(drift) >= drift_threshold_pct
        sig = bucket_signals.get(t.code, "neutral")
        if t.code == "fixed_income" and sig == "neutral":
            sig = "light_green" if drift < _ZERO else "neutral"
        breakdowns.append(
            BucketBreakdownRead(
                code=t.code,
                label=t.label,
                emoji=t.emoji,
                target_pct=_q2(t.target_pct),
                actual_value=actual_val,
                actual_pct=actual_pct,
                drift_pct=drift,
                holding_count=cnt_by_bucket[t.code],
                total_pnl=_q2(pnl_by_bucket[t.code]),
                needs_rebalance=needs_rebalance,
                signal_level=sig,
            )
        )

    return (
        breakdowns,
        _q2(core_total_val),
        _q2(core_total_cost),
        _q2(core_total_pnl),
        _q2(legacy_val),
        _q2(legacy_pnl),
        _q2(sat_val),
    )


def compute_payday_plan(
    *,
    monthly_surplus: Decimal,
    monthly_invest_ratio: Decimal,
    safety_shortfall: Decimal,
    buckets: list[BucketBreakdownRead],
) -> PaydayPlanRead:
    """Allocate this month's surplus: fill safety cushion first, then painlessly rebalance."""
    surplus = max(_ZERO, _q2(monthly_surplus))
    if surplus <= _ZERO:
        return PaydayPlanRead(
            monthly_surplus=_q2(monthly_surplus),
            investable_amount=_ZERO,
            safety_top_up=_ZERO,
            allocations=[],
            note="本月结余未录入或小于等于 0，请先完善「退休倒计时」收入或「记账」月度支出。",
        )

    safety_top_up = min(surplus, max(_ZERO, _q2(safety_shortfall)))
    after_safety = surplus - safety_top_up
    investable = _q2(after_safety * monthly_invest_ratio)

    if investable <= _ZERO:
        return PaydayPlanRead(
            monthly_surplus=surplus,
            investable_amount=_ZERO,
            safety_top_up=safety_top_up,
            allocations=[],
            note=f"安全垫尚有缺口 ¥{safety_shortfall:,.0f}，本月结余优先补齐应急与生活备用金。",
        )

    # Prefer under-allocated core buckets that are NOT in orange/red overheated state.
    weighted_candidates: list[tuple[BucketBreakdownRead, Decimal, str]] = []
    for b in buckets:
        if b.target_pct <= _ZERO:
            continue
        sig_weight = _SIGNAL_PAYDAY_WEIGHT.get(b.signal_level, Decimal("1.00"))
        if sig_weight <= _ZERO:
            continue
        # Under-weight buckets get priority proportional to their gap; if none are
        # under-weight (e.g., empty portfolio), fall back to target_pct.
        if b.drift_pct < _ZERO:
            gap = abs(b.drift_pct)
            weight = gap * sig_weight
            reason = f"当前低配 {b.drift_pct:+.1f}%，优先用新结余无痛补齐"
            weighted_candidates.append((b, weight, reason))

    if not weighted_candidates:
        for b in buckets:
            if b.target_pct <= _ZERO:
                continue
            sig_weight = _SIGNAL_PAYDAY_WEIGHT.get(b.signal_level, Decimal("1.00"))
            if sig_weight <= _ZERO:
                continue
            weight = b.target_pct * sig_weight
            reason = f"按目标权重 {b.target_pct:.0f}% 结合估值状态常规分配"
            weighted_candidates.append((b, weight, reason))

    # If every equity/gold bucket is orange/red, park funds in fixed_income.
    if not weighted_candidates:
        fixed = next((b for b in buckets if b.code == "fixed_income"), None)
        target_bucket = fixed or (buckets[0] if buckets else None)
        if target_bucket is None:
            return PaydayPlanRead(
                monthly_surplus=surplus,
                investable_amount=investable,
                safety_top_up=safety_top_up,
                allocations=[],
                note="暂无可分配的核心资产大类。",
            )
        return PaydayPlanRead(
            monthly_surplus=surplus,
            investable_amount=investable,
            safety_top_up=safety_top_up,
            allocations=[
                PaydayAllocationItem(
                    bucket=target_bucket.code,
                    label=target_bucket.label,
                    emoji=target_bucket.emoji,
                    suggested_amount=investable,
                    signal_level=target_bucket.signal_level,
                    reason="当前风险资产普遍偏高估，本月新钱先停泊稳健固收蓄水池",
                )
            ],
            note="风险资产偏高估，自动转入固收底仓蓄水。",
        )

    total_weight = sum((w for _, w, _ in weighted_candidates), _ZERO)
    allocations: list[PaydayAllocationItem] = []
    allocated_so_far = _ZERO
    for idx, (b, weight, reason) in enumerate(weighted_candidates):
        if idx == len(weighted_candidates) - 1:
            amt = _q2(investable - allocated_so_far)
        else:
            amt = _q2(investable * weight / total_weight)
            allocated_so_far += amt
        if amt <= _ZERO:
            continue
        allocations.append(
            PaydayAllocationItem(
                bucket=b.code,
                label=b.label,
                emoji=b.emoji,
                suggested_amount=amt,
                signal_level=b.signal_level,
                reason=reason,
            )
        )

    allocations.sort(key=lambda item: item.suggested_amount, reverse=True)
    note = (
        f"先补安全垫 ¥{safety_top_up:,.0f}，剩余 ¥{investable:,.0f} 按低配缺口与红绿灯无痛再平衡。"
        if safety_top_up > _ZERO
        else f"安全垫已满额，本月可投 ¥{investable:,.0f} 优先投向低配且未高估的核心资产。"
    )
    return PaydayPlanRead(
        monthly_surplus=surplus,
        investable_amount=investable,
        safety_top_up=safety_top_up,
        allocations=allocations,
        note=note,
    )


# Default per-bucket (take_profit_pct, stop_loss_pct) used when a holding has
# no custom override yet.
DEFAULT_HOLDING_THRESHOLDS: dict[str, tuple[Decimal | None, Decimal | None]] = {
    "fixed_income": (None, None),
    "dividend_fcf": (Decimal("20.00"), Decimal("-10.00")),
    "cn_broad": (Decimal("30.00"), Decimal("-15.00")),
    "overseas_broad": (Decimal("30.00"), Decimal("-15.00")),
    "gold": (Decimal("25.00"), Decimal("-15.00")),
    LEGACY_EXIT_BUCKET: (None, Decimal("-20.00")),
    SATELLITE_ISOLATED_BUCKET: (None, None),
}


def default_thresholds_for_bucket(bucket: str) -> tuple[Decimal | None, Decimal | None]:
    if bucket in DEFAULT_HOLDING_THRESHOLDS:
        return DEFAULT_HOLDING_THRESHOLDS[bucket]
    # Custom equity/tech buckets default to +30% take-profit / -20% risk line.
    return (Decimal("30.00"), Decimal("-20.00"))


def evaluate_holding_alerts(
    *,
    holdings: list[WealthHolding],
    watch_items: list[WealthWatchItem],
    buckets: list[BucketBreakdownRead],
) -> list[HoldingAlertRead]:
    """Generate fundamental-aware take-profit, drawdown checkup, and stop-loss alerts.

    Never recommends blind panic-selling on healthy core broad indices: drawdown
    breaches on `healthy` holdings emit a calming `drawdown_checkup`, while
    drawdown + `deteriorating` fundamentals emits a true `stop_loss` warning.
    """
    watch_by_code = {w.code.strip().upper(): w for w in watch_items if w.code}
    bucket_signals = aggregate_bucket_signals(watch_items)
    alerts: list[HoldingAlertRead] = []
    take_profit_buckets: set[str] = set()

    for h in holdings:
        if h.market_value <= _ZERO:
            continue
        if h.share_class in ("cash", "bond") and h.take_profit_pct is None and h.stop_loss_pct is None:
            continue

        default_tp, default_sl = default_thresholds_for_bucket(h.bucket)
        tp = h.take_profit_pct if h.take_profit_pct is not None else default_tp
        sl = h.stop_loss_pct if h.stop_loss_pct is not None else default_sl
        pnl_pct = _q2(h.holding_pnl / h.cost_basis * _HUNDRED) if h.cost_basis > _ZERO else None
        status = h.fundamental_status or "healthy"
        note_suffix = f" 基本面评估：{h.fundamental_note}" if h.fundamental_note else ""

        matched_watch = watch_by_code.get(h.code.strip().upper()) if h.code else None
        sig = (
            matched_watch.signal_level
            if matched_watch is not None
            else bucket_signals.get(h.bucket, "neutral")
        )

        # 1. Valuation overheat phased take-profit on core holdings.
        # Distinguish QDII exchange-premium red light from true index valuation overheat,
        # and never tell an underwater holding to "take profit".
        is_qdii_premium_only = (
            matched_watch is not None
            and matched_watch.valuation_kind == "qdii_index"
            and matched_watch.qdii_premium_pct is not None
            and matched_watch.qdii_premium_pct > Decimal("2.50")
            and (matched_watch.pe_percentile_10y is None or matched_watch.pe_percentile_10y < Decimal("75"))
        )
        if h.bucket not in SPECIAL_BUCKETS and sig == "red":
            if is_qdii_premium_only:
                prem = matched_watch.qdii_premium_pct  # type: ignore[union-attr]
                if pnl_pct is not None and pnl_pct > _ZERO:
                    take_profit_buckets.add(h.bucket)
                    alerts.append(
                        HoldingAlertRead(
                            kind="valuation_take_profit",
                            severity="success",
                            holding_id=h.id,
                            holding_name=h.name,
                            bucket=h.bucket,
                            pnl_pct=pnl_pct,
                            fundamental_status=status,
                            title=f"「{h.name}」场内溢价高达 +{prem:.1f}%，可趁高溢价分批止盈",
                            detail=f"当前浮盈 {pnl_pct:+.1f}% 且场内溢价显著偏高，严禁加仓。{note_suffix}".strip(),
                            suggested_action="可趁高溢价小幅止盈 20%~25% 落袋，或待溢价回落后换回场外低费率份额。",
                        )
                    )
                else:
                    alerts.append(
                        HoldingAlertRead(
                            kind="drawdown_checkup",
                            severity="warning",
                            holding_id=h.id,
                            holding_name=h.name,
                            bucket=h.bucket,
                            pnl_pct=pnl_pct,
                            fundamental_status=status,
                            title=f"「{h.name}」场内高溢价（+{prem:.1f}%），严禁场内加仓",
                            detail=f"红灯由场内 QDII 溢价过高触发，当前尚未盈利，不建议盲目止盈或割肉。{note_suffix}".strip(),
                            suggested_action="严禁在场内溢价高于 2.5% 时追买；暂按原仓位持有，待溢价回落或改用场外限额慢投。",
                        )
                    )
                continue

            if pnl_pct is None or pnl_pct > _ZERO:
                take_profit_buckets.add(h.bucket)
                alerts.append(
                    HoldingAlertRead(
                        kind="valuation_take_profit",
                        severity="success",
                        holding_id=h.id,
                        holding_name=h.name,
                        bucket=h.bucket,
                        pnl_pct=pnl_pct,
                        fundamental_status=status,
                        title=f"「{h.name}」估值进入高估红灯区，触发阶梯止盈",
                        detail=f"对应指数估值已处于历史高位（红灯）。{note_suffix}".strip(),
                        suggested_action="建议按纪律先分批止盈 25% 落袋转入稳健固收底仓，保留底仓防卖飞。",
                    )
                )
                continue

        # 2. Target gain take-profit (checked against valuation & fundamentals).
        if tp is not None and pnl_pct is not None and pnl_pct >= tp:
            take_profit_buckets.add(h.bucket)
            if h.bucket == LEGACY_EXIT_BUCKET:
                alerts.append(
                    HoldingAlertRead(
                        kind="take_profit",
                        severity="success",
                        holding_id=h.id,
                        holding_name=h.name,
                        bucket=h.bucket,
                        pnl_pct=pnl_pct,
                        fundamental_status=status,
                        title=f"旧仓「{h.name}」已达退出目标（{pnl_pct:+.1f}%）",
                        detail=f"已达到设定的退出目标线（{tp:+.1f}%）。{note_suffix}".strip(),
                        suggested_action="建议按计划分批减仓退出，并置换至低估核心宽基或固收底仓。",
                    )
                )
            elif sig in ("orange", "red") or status in ("watch", "deteriorating"):
                alerts.append(
                    HoldingAlertRead(
                        kind="take_profit",
                        severity="success",
                        holding_id=h.id,
                        holding_name=h.name,
                        bucket=h.bucket,
                        pnl_pct=pnl_pct,
                        fundamental_status=status,
                        title=f"「{h.name}」达到止盈线（{pnl_pct:+.1f}%）且估值/基本面偏热",
                        detail=f"已突破设定止盈目标 {tp:+.1f}%。{note_suffix}".strip(),
                        suggested_action="建议先分批止盈 20%~30% 落袋进固收底仓，锁定长期收益。",
                    )
                )
            else:
                alerts.append(
                    HoldingAlertRead(
                        kind="take_profit",
                        severity="success",
                        holding_id=h.id,
                        holding_name=h.name,
                        bucket=h.bucket,
                        pnl_pct=pnl_pct,
                        fundamental_status=status,
                        title=f"「{h.name}」达到目标收益（{pnl_pct:+.1f}%），基本面仍稳健",
                        detail=f"当前估值未过热且基本面稳健。{note_suffix}".strip(),
                        suggested_action="可小幅止盈 15% 锁利，或继续持有并上移移动止盈线。",
                    )
                )
            continue

        # 3. Drawdown breach: stop-loss ONLY when fundamentals deteriorate; otherwise checkup.
        if sl is not None and pnl_pct is not None and pnl_pct <= sl:
            if status == "deteriorating":
                alerts.append(
                    HoldingAlertRead(
                        kind="stop_loss",
                        severity="danger",
                        holding_id=h.id,
                        holding_name=h.name,
                        bucket=h.bucket,
                        pnl_pct=pnl_pct,
                        fundamental_status=status,
                        title=f"「{h.name}」基本面转弱且跌破止损线（{pnl_pct:+.1f}%）",
                        detail=f"已突破风控线 {sl:.1f}%，且基本面评级为「转弱」。{note_suffix}".strip(),
                        suggested_action="严禁继续补仓摊平！建议制定分批止损/减仓计划，将资金转入稳健固收或低估核心宽基。",
                    )
                )
            elif status == "watch":
                alerts.append(
                    HoldingAlertRead(
                        kind="drawdown_checkup",
                        severity="warning",
                        holding_id=h.id,
                        holding_name=h.name,
                        bucket=h.bucket,
                        pnl_pct=pnl_pct,
                        fundamental_status=status,
                        title=f"「{h.name}」触及风控线（{pnl_pct:+.1f}%），基本面待观察",
                        detail=f"已达风控警戒线 {sl:.1f}%，当前基本面为「观察」。{note_suffix}".strip(),
                        suggested_action="暂停一切补仓动作，等待下期基本面复盘确认后再决定继续持有或分批减仓。",
                    )
                )
            elif h.bucket == LEGACY_EXIT_BUCKET:
                alerts.append(
                    HoldingAlertRead(
                        kind="drawdown_checkup",
                        severity="warning",
                        holding_id=h.id,
                        holding_name=h.name,
                        bucket=h.bucket,
                        pnl_pct=pnl_pct,
                        fundamental_status=status,
                        title=f"旧仓「{h.name}」触及风控线（{pnl_pct:+.1f}%），严禁补仓摊平",
                        detail=f"该标的位于「旧仓过渡清理区」，已达警戒线 {sl:.1f}%，但底层基本面尚未恶化。{note_suffix}".strip(),
                        suggested_action="严禁加仓摊平！保持不动，耐心等待行业轮动反弹窗口分批退出，置换至核心宽基或固收。",
                    )
                )
            else:
                alerts.append(
                    HoldingAlertRead(
                        kind="drawdown_checkup",
                        severity="warning",
                        holding_id=h.id,
                        holding_name=h.name,
                        bucket=h.bucket,
                        pnl_pct=pnl_pct,
                        fundamental_status=status,
                        title=f"「{h.name}」触及回撤警戒（{pnl_pct:+.1f}%），但基本面稳健",
                        detail=f"已达警戒线 {sl:.1f}%，但底层基本面仍稳健（非逻辑破坏）。{note_suffix}".strip(),
                        suggested_action="请勿恐慌割肉！继续按 5~10 年慢投资纪律持有，仅按既定小额定投或网格纪律执行。",
                    )
                )

    # 4. Overweight core bucket rebalance take-profit (only when profitable and not already alerted).
    for b in buckets:
        if (
            b.needs_rebalance
            and b.drift_pct > _ZERO
            and b.total_pnl > _ZERO
            and b.code not in take_profit_buckets
            and b.code != "fixed_income"
        ):
            alerts.append(
                HoldingAlertRead(
                    kind="rebalance_take_profit",
                    severity="success",
                    holding_id=None,
                    holding_name=b.label,
                    bucket=b.code,
                    pnl_pct=None,
                    fundamental_status="healthy",
                    title=f"「{b.label}」超配 +{b.drift_pct:.1f}%，可考虑再平衡止盈",
                    detail=f"当前占比 {b.actual_pct:.1f}%（目标 {b.target_pct:.0f}%），累计浮盈 ¥{b.total_pnl:,.0f}。",
                    suggested_action="优先用后续新增结余补其他低配资产；若半年再平衡日仍超配，可小幅止盈超额部分进固收。",
                )
            )

    severity_rank = {"danger": 0, "success": 1, "warning": 2}
    alerts.sort(key=lambda a: (severity_rank.get(a.severity, 3), a.holding_name))
    return alerts


__all__ = [
    "DEFAULT_HOLDING_THRESHOLDS",
    "SignalEvaluation",
    "aggregate_bucket_signals",
    "aggregate_market_temperature",
    "compute_bucket_breakdown",
    "compute_erp",
    "compute_payday_plan",
    "default_thresholds_for_bucket",
    "detect_holding_warnings",
    "evaluate_holding_alerts",
    "evaluate_watch_signal",
    "validate_target_allocations",
    "validate_valuation_thresholds",
]
