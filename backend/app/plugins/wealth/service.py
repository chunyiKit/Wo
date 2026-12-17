"""Family wealth (家庭理财) business service — dashboard aggregation, cross-plugin
cashflow integration, snapshot export, briefing publishing, and home-card preview.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.models.plugin import InstalledPlugin
from app.plugins.accounting.service import get_budget, month_total
from app.plugins.registry import PluginPreview
from app.plugins.retirement import service as retirement_service
from app.plugins.wealth import rules, valuation
from app.plugins.wealth.models import (
    LEGACY_EXIT_BUCKET,
    SATELLITE_ISOLATED_BUCKET,
    AgentFundamentalPatch,
    AgentHoldingFixItem,
    AgentTradeRequest,
    BriefingActionItem,
    BriefingNewsItem,
    BucketTarget,
    ValuationThresholds,
    WealthAgentSnapshot,
    WealthBriefing,
    WealthBriefingCreate,
    WealthBriefingRead,
    WealthConfig,
    WealthConfigRead,
    WealthDashboardRead,
    WealthDecision,
    WealthDecisionRead,
    WealthHolding,
    WealthHoldingRead,
    WealthWatchItem,
    WealthWatchRead,
)
from app.services import notification as notification_service
from app.services.ai import AiError, ai_complete_text
from app.services.membership import (
    MemberInfo,
    author_avatar_url,
    historical_member_info,
    member_info_map,
)

logger = logging.getLogger(__name__)

_ZERO = Decimal("0")
_CENT = Decimal("0.01")
_HUNDRED = Decimal("100")
_DEEPLINK = "wo://family/{fid}/plugins/wealth"

_TEMPERATURE_LABEL: dict[str, str] = {
    "deep_green": "极度低估 · 加速定投",
    "light_green": "偏低估 · 稳步定投",
    "yellow": "估值合理 · 平衡持有",
    "orange": "偏高估 · 暂缓加仓",
    "red": "高估狂热 · 阶梯止盈",
    "neutral": "待同步估值",
}


def _q2(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _prev_month(year: int, month: int) -> tuple[int, int]:
    return (year - 1, 12) if month == 1 else (year, month - 1)


# ── Read builders (inject creator avatar — see AGENTS.md) ─────────────────────


def build_config_read(row: WealthConfig) -> WealthConfigRead:
    targets = [BucketTarget.model_validate(b) for b in (row.target_allocations or [])]
    thresholds = ValuationThresholds.model_validate(row.valuation_thresholds or {})
    return WealthConfigRead(
        emergency_fund_target=row.emergency_fund_target,
        living_expense_months=row.living_expense_months,
        monthly_invest_ratio=row.monthly_invest_ratio,
        rebalance_drift_pct=row.rebalance_drift_pct,
        qdii_max_premium_pct=row.qdii_max_premium_pct,
        target_allocations=targets,
        valuation_thresholds=thresholds,
        updated_at=row.updated_at,
    )


def build_holding_read(
    row: WealthHolding,
    members: dict[UUID, MemberInfo],
) -> WealthHoldingRead:
    pnl_pct: Decimal | None = None
    if row.cost_basis > _ZERO:
        pnl_pct = _q2(row.holding_pnl / row.cost_basis * _HUNDRED)
    base = WealthHoldingRead.model_validate(row, from_attributes=True)
    info = historical_member_info(members, row.created_by)
    return base.model_copy(
        update={
            "pnl_pct": pnl_pct,
            "creator_name": info.name if info else None,
            "creator_emoji": info.emoji if info else None,
            "creator_avatar_url": author_avatar_url(row.family_id, row.created_by, info),
        }
    )


def build_watch_read(row: WealthWatchItem) -> WealthWatchRead:
    return WealthWatchRead.model_validate(row, from_attributes=True)


def build_briefing_read(
    row: WealthBriefing,
    members: dict[UUID, MemberInfo],
) -> WealthBriefingRead:
    info = historical_member_info(members, row.created_by)
    news = [BriefingNewsItem.model_validate(item) for item in (row.news_highlights or [])]
    actions = [BriefingActionItem.model_validate(item) for item in (row.action_items or [])]
    return WealthBriefingRead(
        id=row.id,
        family_id=row.family_id,
        period_label=row.period_label,
        title=row.title,
        market_temperature=row.market_temperature,
        summary=row.summary,
        news_highlights=news,
        action_items=actions,
        legacy_exit_notes=row.legacy_exit_notes,
        risk_warnings=[str(w) for w in (row.risk_warnings or [])],
        raw_markdown=row.raw_markdown,
        model_name=row.model_name,
        source=row.source,
        created_at=row.created_at,
        created_by=row.created_by,
        creator_name=info.name if info else None,
        creator_emoji=info.emoji if info else None,
        creator_avatar_url=author_avatar_url(row.family_id, row.created_by, info),
    )


def build_decision_read(
    row: WealthDecision,
    members: dict[UUID, MemberInfo],
) -> WealthDecisionRead:
    info = historical_member_info(members, row.created_by)
    return WealthDecisionRead(
        id=row.id,
        family_id=row.family_id,
        briefing_id=row.briefing_id,
        holding_id=row.holding_id,
        action_type=row.action_type,
        target_name=row.target_name,
        amount=row.amount,
        rationale=row.rationale,
        snapshot_signal=row.snapshot_signal,
        executed_at=row.executed_at,
        created_by=row.created_by,
        creator_name=info.name if info else None,
        creator_emoji=info.emoji if info else None,
        creator_avatar_url=author_avatar_url(row.family_id, row.created_by, info),
    )


# ── Lazy family initialization & getters ──────────────────────────────────────


async def get_or_init_config(session: AsyncSession, family_id: UUID) -> WealthConfig:
    """Return the family's WealthConfig, seeding defaults + default watchlist on first use."""
    cfg = await session.get(WealthConfig, family_id)
    if cfg is None:
        cfg = WealthConfig(family_id=family_id)
        session.add(cfg)
        await session.flush()

    count_stmt = (
        select(func.count())
        .select_from(WealthWatchItem)
        .where(WealthWatchItem.family_id == family_id)
    )
    watch_count = int((await session.execute(count_stmt)).scalar_one())
    if watch_count == 0:
        for seed in valuation.DEFAULT_WATCHLIST:
            session.add(WealthWatchItem(family_id=family_id, **seed))
        await session.flush()

    return cfg


async def list_holdings(session: AsyncSession, family_id: UUID) -> list[WealthHolding]:
    stmt = (
        select(WealthHolding)
        .where(WealthHolding.family_id == family_id)
        .order_by(WealthHolding.bucket.asc(), WealthHolding.market_value.desc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def list_watchlist(session: AsyncSession, family_id: UUID) -> list[WealthWatchItem]:
    await get_or_init_config(session, family_id)
    stmt = (
        select(WealthWatchItem)
        .where(WealthWatchItem.family_id == family_id)
        .order_by(WealthWatchItem.bucket.asc(), WealthWatchItem.created_at.asc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def list_briefings(
    session: AsyncSession, family_id: UUID, *, limit: int = 30
) -> list[WealthBriefing]:
    stmt = (
        select(WealthBriefing)
        .where(WealthBriefing.family_id == family_id)
        .order_by(WealthBriefing.created_at.desc())
        .limit(limit)
    )
    return list((await session.execute(stmt)).scalars().all())


async def list_decisions(
    session: AsyncSession, family_id: UUID, *, limit: int = 60
) -> list[WealthDecision]:
    stmt = (
        select(WealthDecision)
        .where(WealthDecision.family_id == family_id)
        .order_by(WealthDecision.executed_at.desc())
        .limit(limit)
    )
    return list((await session.execute(stmt)).scalars().all())


# ── Cross-plugin helpers (accounting + retirement) ────────────────────────────


async def _plugin_installed(session: AsyncSession, family_id: UUID, plugin_id: str) -> bool:
    stmt = (
        select(func.count())
        .select_from(InstalledPlugin)
        .where(
            InstalledPlugin.family_id == family_id,
            InstalledPlugin.plugin_id == plugin_id,
        )
    )
    return int((await session.execute(stmt)).scalar_one()) > 0


async def average_monthly_expense(
    session: AsyncSession,
    family_id: UUID,
    *,
    today: date,
    months: int = 6,
) -> Decimal:
    """Average non-zero monthly expense over the last up-to-N full calendar months."""
    y, m = today.year, today.month
    totals: list[Decimal] = []
    for _ in range(months):
        y, m = _prev_month(y, m)
        t = await month_total(session, family_id, year=y, month=m)
        if t > _ZERO:
            totals.append(t)
    if totals:
        return _q2(sum(totals, _ZERO) / Decimal(len(totals)))
    budget = await get_budget(session, family_id)
    return _q2(budget) if budget is not None else _ZERO


# ── Dashboard & Agent Snapshot ────────────────────────────────────────────────


async def compute_dashboard(
    session: AsyncSession,
    family_id: UUID,
    *,
    today: date | None = None,
) -> WealthDashboardRead:
    """Aggregate family holdings, valuation signals, cross-plugin safety cushion & payday plan."""
    today = today or date.today()
    cfg = await get_or_init_config(session, family_id)
    cfg_read = build_config_read(cfg)

    holdings = await list_holdings(session, family_id)
    watch_items = await list_watchlist(session, family_id)
    briefings = await list_briefings(session, family_id, limit=1)
    members = await member_info_map(session, family_id)

    bucket_signals = rules.aggregate_bucket_signals(watch_items)
    core_codes = {t.code for t in cfg_read.target_allocations}
    market_temp = rules.aggregate_market_temperature(watch_items, core_codes)

    (
        buckets,
        core_val,
        core_cost,
        core_pnl,
        legacy_val,
        legacy_pnl,
        sat_val,
    ) = rules.compute_bucket_breakdown(
        holdings,
        cfg_read.target_allocations,
        cfg_read.rebalance_drift_pct,
        bucket_signals,
    )
    sat_pnl = _q2(
        sum((h.holding_pnl for h in holdings if h.bucket == SATELLITE_ISOLATED_BUCKET), _ZERO)
    )
    core_pnl_pct = _q2(core_pnl / core_cost * _HUNDRED) if core_cost > _ZERO else None
    grand_val = _q2(core_val + legacy_val + sat_val)
    grand_pnl = _q2(core_pnl + legacy_pnl + sat_pnl)

    acct_installed = await _plugin_installed(session, family_id, "accounting")
    retire_installed = await _plugin_installed(session, family_id, "retirement")
    avg_exp = await average_monthly_expense(session, family_id, today=today)
    retire_dash = await retirement_service.compute_dashboard(session, family_id, today=today)

    safety_target = _q2(
        cfg_read.emergency_fund_target + avg_exp * Decimal(cfg_read.living_expense_months)
    )
    # Liquid deposits from retirement plugin; fall back to cash-class holdings if retirement
    # has no deposit accounts recorded yet.
    liquid_deposit = retire_dash.total_deposit
    if liquid_deposit <= _ZERO:
        liquid_deposit = _q2(
            sum((h.market_value for h in holdings if h.share_class == "cash"), _ZERO)
        )
    shortfall = max(_ZERO, _q2(safety_target - liquid_deposit))
    covered = shortfall <= _ZERO

    monthly_income = retire_dash.monthly_income
    monthly_debt = retire_dash.monthly_debt
    monthly_surplus = retire_dash.monthly_surplus
    if monthly_surplus <= _ZERO and monthly_income > _ZERO:
        monthly_surplus = _q2(monthly_income - monthly_debt - avg_exp)

    payday = rules.compute_payday_plan(
        monthly_surplus=monthly_surplus,
        monthly_invest_ratio=cfg_read.monthly_invest_ratio,
        safety_shortfall=shortfall,
        buckets=buckets,
    )
    warnings = rules.detect_holding_warnings(holdings)
    holding_alerts = rules.evaluate_holding_alerts(
        holdings=holdings,
        watch_items=watch_items,
        buckets=buckets,
    )
    latest_briefing = build_briefing_read(briefings[0], members) if briefings else None

    return WealthDashboardRead(
        core_total_value=core_val,
        core_total_cost=core_cost,
        core_total_pnl=core_pnl,
        core_pnl_pct=core_pnl_pct,
        legacy_exit_value=legacy_val,
        legacy_exit_pnl=legacy_pnl,
        satellite_value=sat_val,
        satellite_pnl=sat_pnl,
        grand_total_value=grand_val,
        grand_total_pnl=grand_pnl,
        avg_monthly_expense=avg_exp,
        safety_cushion_target=safety_target,
        available_liquid_deposit=liquid_deposit,
        safety_cushion_covered=covered,
        safety_cushion_shortfall=shortfall,
        monthly_income=monthly_income,
        monthly_debt=monthly_debt,
        monthly_surplus=monthly_surplus,
        accounting_installed=acct_installed,
        retirement_installed=retire_installed,
        buckets=buckets,
        warnings=warnings,
        holding_alerts=holding_alerts,
        payday_plan=payday,
        market_temperature=market_temp,
        latest_briefing=latest_briefing,
        watchlist_count=len(watch_items),
        holding_count=len(holdings),
        config=cfg_read,
    )


async def build_agent_snapshot(
    session: AsyncSession,
    family_id: UUID,
) -> WealthAgentSnapshot:
    """Export sanitized portfolio + valuation snapshot for Mac Antigravity agent."""
    dash = await compute_dashboard(session, family_id)
    holdings = await list_holdings(session, family_id)
    watch_items = await list_watchlist(session, family_id)
    all_holdings = [
        {
            "id": str(h.id),
            "name": h.name,
            "code": h.code,
            "channel": h.channel,
            "share_class": h.share_class,
            "bucket": h.bucket,
            "owner_label": h.owner_label,
            "market_value": str(h.market_value),
            "cost_basis": str(h.cost_basis),
            "holding_pnl": str(h.holding_pnl),
            "pnl_pct": str(_q2(h.holding_pnl / h.cost_basis * _HUNDRED))
            if h.cost_basis > _ZERO
            else None,
            "shares": str(h.shares) if h.shares is not None else None,
            "unit_cost": str(h.unit_cost) if h.unit_cost is not None else None,
            "current_price": str(h.current_price) if h.current_price is not None else None,
            "take_profit_pct": str(h.take_profit_pct) if h.take_profit_pct is not None else None,
            "stop_loss_pct": str(h.stop_loss_pct) if h.stop_loss_pct is not None else None,
            "fundamental_status": h.fundamental_status,
            "fundamental_note": h.fundamental_note,
            "exit_target_note": h.exit_target_note,
            "auto_dca_active": h.auto_dca_active,
        }
        for h in holdings
    ]
    legacy_holdings = [item for item in all_holdings if item["bucket"] == LEGACY_EXIT_BUCKET]
    return WealthAgentSnapshot(
        generated_at=datetime.now(UTC),
        family_id=family_id,
        market_temperature=dash.market_temperature,
        safety_cushion_target=dash.safety_cushion_target,
        available_liquid_deposit=dash.available_liquid_deposit,
        safety_cushion_covered=dash.safety_cushion_covered,
        safety_cushion_shortfall=dash.safety_cushion_shortfall,
        avg_monthly_expense=dash.avg_monthly_expense,
        monthly_surplus=dash.monthly_surplus,
        core_total_value=dash.core_total_value,
        core_total_pnl=dash.core_total_pnl,
        core_pnl_pct=dash.core_pnl_pct,
        legacy_exit_value=dash.legacy_exit_value,
        legacy_exit_pnl=dash.legacy_exit_pnl,
        satellite_value=dash.satellite_value,
        buckets=dash.buckets,
        warnings=dash.warnings,
        holding_alerts=dash.holding_alerts,
        payday_plan=dash.payday_plan,
        watchlist=[build_watch_read(w) for w in watch_items],
        holdings=all_holdings,
        legacy_holdings=legacy_holdings,
        config=dash.config,
    )


# ── Agent Trade Recording, Fundamentals & Data Fixes ─────────────────────────


def _find_holding_for_trade(
    holdings: list[WealthHolding],
    payload: AgentTradeRequest,
) -> WealthHolding | None:
    if payload.holding_id is not None:
        for h in holdings:
            if h.id == payload.holding_id:
                return h
    code = payload.code.strip().upper() if payload.code else None
    if code:
        for h in holdings:
            if h.code and h.code.strip().upper() == code and h.channel == payload.channel:
                return h
        for h in holdings:
            if h.code and h.code.strip().upper() == code:
                return h
    target_name = payload.name.strip().lower()
    for h in holdings:
        if h.name.strip().lower() == target_name and h.channel == payload.channel:
            return h
    return None


async def record_agent_trade(
    session: AsyncSession,
    family_id: UUID,
    payload: AgentTradeRequest,
) -> tuple[WealthHolding, WealthDecision, bool]:
    """Atomically apply a buy/dca/sell trade to holdings AND append a decision log."""
    now = payload.executed_at or datetime.now(UTC)
    holdings = await list_holdings(session, family_id)
    watch_items = await list_watchlist(session, family_id)
    briefings = await list_briefings(session, family_id, limit=1)

    holding = _find_holding_for_trade(holdings, payload)
    created_holding = False
    is_sell = payload.action_type in ("sell", "swap")

    if holding is None:
        if is_sell:
            raise ValueError("未找到待卖出/减仓的对应持仓，请确认标的代码或 holding_id")
        default_tp, default_sl = rules.default_thresholds_for_bucket(payload.bucket)
        shares = payload.shares_delta
        if shares is None and payload.price is not None and payload.price > _ZERO:
            shares = (payload.amount / payload.price).quantize(Decimal("0.0001"))
        holding = WealthHolding(
            family_id=family_id,
            name=payload.name.strip(),
            code=payload.code.strip() if payload.code else None,
            channel=payload.channel,
            share_class=payload.share_class,
            bucket=payload.bucket,
            owner_label=payload.owner_label,
            market_value=_q2(payload.amount),
            cost_basis=_q2(payload.amount),
            holding_pnl=_ZERO,
            shares=shares,
            unit_cost=payload.price,
            current_price=payload.price,
            take_profit_pct=(
                payload.take_profit_pct if payload.take_profit_pct is not None else default_tp
            ),
            stop_loss_pct=(
                payload.stop_loss_pct if payload.stop_loss_pct is not None else default_sl
            ),
            fundamental_status=payload.fundamental_status or "healthy",
            fundamental_note=payload.fundamental_note,
            fundamental_updated_at=now if payload.fundamental_status else None,
            auto_dca_active=False,
            created_at=now,
            updated_at=now,
        )
        session.add(holding)
        await session.flush()
        created_holding = True
    else:
        if is_sell:
            prev_val = holding.market_value
            new_val = max(_ZERO, _q2(prev_val - payload.amount))
            if prev_val > _ZERO:
                keep_ratio = new_val / prev_val
                holding.cost_basis = _q2(holding.cost_basis * keep_ratio)
                if holding.shares is not None:
                    holding.shares = (holding.shares * keep_ratio).quantize(Decimal("0.0001"))
            else:
                holding.cost_basis = _ZERO
            holding.market_value = new_val
            holding.holding_pnl = _q2(holding.market_value - holding.cost_basis)
        else:
            # Buy / DCA / Rebalance add: update cost_basis, shares, weighted unit_cost, market_value.
            new_cost = _q2(holding.cost_basis + payload.amount)
            delta_shares = payload.shares_delta
            if delta_shares is None and payload.price is not None and payload.price > _ZERO:
                delta_shares = (payload.amount / payload.price).quantize(Decimal("0.0001"))
            if holding.shares is not None and delta_shares is not None:
                new_shares = (holding.shares + delta_shares).quantize(Decimal("0.0001"))
                holding.shares = new_shares
                if new_shares > _ZERO:
                    holding.unit_cost = (new_cost / new_shares).quantize(Decimal("0.0001"))
                if payload.price is not None:
                    holding.current_price = payload.price
                    holding.market_value = _q2(new_shares * payload.price)
                else:
                    holding.market_value = _q2(holding.market_value + payload.amount)
            else:
                holding.market_value = _q2(holding.market_value + payload.amount)
                if payload.price is not None:
                    holding.current_price = payload.price
            holding.cost_basis = new_cost
            holding.holding_pnl = _q2(holding.market_value - holding.cost_basis)

        if payload.fundamental_status is not None:
            holding.fundamental_status = payload.fundamental_status
            holding.fundamental_updated_at = now
        if payload.fundamental_note is not None:
            holding.fundamental_note = payload.fundamental_note
        if payload.take_profit_pct is not None:
            holding.take_profit_pct = payload.take_profit_pct
        if payload.stop_loss_pct is not None:
            holding.stop_loss_pct = payload.stop_loss_pct
        holding.updated_at = now
        session.add(holding)

    # Resolve signal snapshot from matching watchlist item when not explicitly supplied.
    sig = payload.snapshot_signal
    if sig is None and holding.code:
        matched_w = next(
            (w for w in watch_items if w.code.upper() == holding.code.upper()),
            None,
        )
        if matched_w is not None:
            sig = matched_w.signal_level  # type: ignore[assignment]

    briefing_id = payload.briefing_id or (briefings[0].id if briefings else None)
    decision = WealthDecision(
        family_id=family_id,
        briefing_id=briefing_id,
        holding_id=holding.id,
        action_type=payload.action_type,
        target_name=f"{holding.name} ({holding.code})" if holding.code else holding.name,
        amount=_q2(payload.amount),
        rationale=payload.rationale.strip(),
        snapshot_signal=sig,
        executed_at=now,
        created_by=None,
    )
    session.add(decision)
    await session.flush()

    if payload.notify:
        await notification_service.notify_family(
            session,
            family_id=family_id,
            notification_type="wealth_briefing_published",
            title=f"已录入交易：{decision.target_name}",
            body=f"金额 ¥{decision.amount:,.0f} · {decision.rationale[:60]}",
            icon_emoji="📝",
            deeplink=_DEEPLINK.format(fid=family_id),
        )

    return holding, decision, created_holding


async def apply_agent_fundamentals(
    session: AsyncSession,
    family_id: UUID,
    patches: list[AgentFundamentalPatch],
) -> list[WealthHolding]:
    """Batch-update fundamental status/notes and default TP/SL thresholds across holdings."""
    now = datetime.now(UTC)
    holdings = await list_holdings(session, family_id)
    updated: list[WealthHolding] = []
    seen: set[UUID] = set()

    for p in patches:
        matches: list[WealthHolding] = []
        for h in holdings:
            if p.holding_id is not None and h.id == p.holding_id:
                matches.append(h)
            elif p.code and h.code and h.code.strip().upper() == p.code.strip().upper():
                matches.append(h)
            elif p.name_contains and p.name_contains.lower() in h.name.lower():
                matches.append(h)
            elif (
                p.holding_id is None
                and not p.code
                and not p.name_contains
                and p.bucket
                and h.bucket == p.bucket
            ):
                matches.append(h)

        for h in matches:
            h.fundamental_status = p.fundamental_status
            h.fundamental_note = p.fundamental_note.strip()
            h.fundamental_updated_at = now
            if p.take_profit_pct is not None:
                h.take_profit_pct = p.take_profit_pct
            if p.stop_loss_pct is not None:
                h.stop_loss_pct = p.stop_loss_pct
            h.updated_at = now
            session.add(h)
            if h.id not in seen:
                seen.add(h.id)
                updated.append(h)

    await session.flush()
    return updated


async def apply_agent_holding_fixes(
    session: AsyncSession,
    family_id: UUID,
    fixes: list[AgentHoldingFixItem],
) -> list[WealthHolding]:
    """Targeted data-hygiene fixes (e.g. OCR PnL decimal typo or stale auto_dca_active flags)."""
    now = datetime.now(UTC)
    updated: list[WealthHolding] = []
    for f in fixes:
        row = await session.get(WealthHolding, f.holding_id)
        if row is None or row.family_id != family_id:
            continue
        data = f.model_dump(exclude_unset=True, exclude={"holding_id"})
        for k, v in data.items():
            setattr(row, k, v)
        if "cost_basis" not in data and ("market_value" in data or "holding_pnl" in data):
            row.cost_basis = max(_ZERO, _q2(row.market_value - row.holding_pnl))
        if "fundamental_status" in data:
            row.fundamental_updated_at = now
        row.updated_at = now
        session.add(row)
        updated.append(row)
    await session.flush()
    return updated


# ── Briefings publishing & optional family AI fallback ────────────────────────


async def publish_briefing(
    session: AsyncSession,
    family_id: UUID,
    payload: WealthBriefingCreate,
    *,
    created_by: UUID | None = None,
) -> WealthBriefing:
    row = WealthBriefing(
        family_id=family_id,
        period_label=payload.period_label.strip(),
        title=payload.title.strip(),
        market_temperature=payload.market_temperature,
        summary=payload.summary.strip(),
        news_highlights=[n.model_dump() for n in payload.news_highlights],
        action_items=[a.model_dump() for a in payload.action_items],
        legacy_exit_notes=payload.legacy_exit_notes.strip()
        if payload.legacy_exit_notes
        else None,
        risk_warnings=[w.strip() for w in payload.risk_warnings if w.strip()],
        raw_markdown=payload.raw_markdown.strip() or payload.summary.strip(),
        model_name=payload.model_name.strip() or "Gemini 4 Neon",
        source=payload.source,
        created_by=created_by,
    )
    session.add(row)
    await session.flush()

    if payload.notify:
        await notification_service.notify_family(
            session,
            family_id=family_id,
            notification_type="wealth_briefing_published",
            title=f"新理财研报：{row.title}",
            body=row.summary[:80],
            icon_emoji="📊",
            deeplink=_DEEPLINK.format(fid=family_id),
        )
    return row


async def generate_briefing_with_family_ai(
    session: AsyncSession,
    family_id: UUID,
    *,
    actor_id: UUID,
) -> WealthBriefing:
    """In-app fallback: generate a briefing directly using the family's configured text AI."""
    snapshot = await build_agent_snapshot(session, family_id)
    now_local = datetime.now(UTC)
    period = f"{now_local.year:04d}-{now_local.month:02d}-{now_local.day:02d} 家庭AI简报"

    system = (
        "你是稳健家庭理财顾问，专注中国A股宽基指数、红利低波、美股宽基与黄金大类资产配置。"
        "严禁鼓励盲目越跌越补摊平行业ETF。只输出一个合法 JSON 对象，不要代码块包裹。"
    )
    user = (
        "根据以下脱敏家庭理财持仓与估值快照 JSON，输出一份简明结构化行动简报：\n"
        f"{snapshot.model_dump_json(indent=2)}\n\n"
        "请严格返回如下 JSON 字段：\n"
        '{"title":"不超过28字标题","market_temperature":"deep_green|light_green|yellow|orange|red|neutral",'
        '"summary":"120字以内核心结论",'
        '"action_items":[{"bucket":"cn_broad","action":"分批定投","amount_hint":"建议金额或比例","reason":"理由","priority":"high"}],'
        '"legacy_exit_notes":"对旧仓过渡区（如行业ETF/恒生科技C）的纪律建议",'
        '"risk_warnings":["最多3条风控提醒"],'
        '"raw_markdown":"完整中文 Markdown 复盘报告"}'
    )

    res = await ai_complete_text(
        session=session,
        family_id=family_id,
        ai_type="text",
        system=system,
        user=user,
        max_tokens=2200,
    )
    raw = res.content.strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[1] if "\n" in raw else raw
        raw = raw.rsplit("```", 1)[0].strip()
    try:
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError("not a dict")
    except Exception as exc:  # noqa: BLE001
        raise AiError("家庭 AI 返回的简报格式解析失败") from exc

    payload = WealthBriefingCreate(
        period_label=period,
        title=str(parsed.get("title") or "家庭理财即时复盘")[:120],
        market_temperature=parsed.get("market_temperature") or snapshot.market_temperature,
        summary=str(parsed.get("summary") or "已完成当前持仓与估值状态复盘。"),
        news_highlights=[],
        action_items=[
            BriefingActionItem.model_validate(a)
            for a in (parsed.get("action_items") or [])
            if isinstance(a, dict)
        ],
        legacy_exit_notes=parsed.get("legacy_exit_notes"),
        risk_warnings=[str(w) for w in (parsed.get("risk_warnings") or [])],
        raw_markdown=str(parsed.get("raw_markdown") or parsed.get("summary") or ""),
        model_name=res.model or "家庭 AI",
        source="family_ai",
        notify=False,
    )
    return await publish_briefing(session, family_id, payload, created_by=actor_id)


# ── Home-card preview hook ────────────────────────────────────────────────────


async def preview_hook(
    session: AsyncSession,
    ip: InstalledPlugin,
    _viewer_id: UUID | None = None,
) -> PluginPreview:
    """Home card: market temperature + safety/payday or latest briefing status."""
    dash = await compute_dashboard(session, ip.family_id)
    primary = _TEMPERATURE_LABEL.get(dash.market_temperature, "家庭理财")

    tone: str | None = None
    if not dash.safety_cushion_covered and dash.safety_cushion_shortfall > _ZERO:
        secondary = f"安全垫差 ¥{dash.safety_cushion_shortfall:,.0f}"
        tone = "warning"
    elif dash.payday_plan.investable_amount > _ZERO:
        secondary = f"月可投 ¥{dash.payday_plan.investable_amount:,.0f}"
    elif dash.holding_count > 0:
        sign = "+" if dash.grand_total_pnl >= _ZERO else ""
        secondary = f"持仓 ¥{dash.grand_total_value:,.0f} ({sign}¥{dash.grand_total_pnl:,.0f})"
    else:
        secondary = "点击导入持仓与配置"

    badge: str | None = None
    danger_alerts = [a for a in dash.holding_alerts if a.severity == "danger"]
    tp_alerts = [a for a in dash.holding_alerts if a.severity == "success"]
    if danger_alerts:
        badge = f"{len(danger_alerts)}止损"
        tone = "danger"
    elif tp_alerts:
        badge = f"{len(tp_alerts)}止盈"
    elif dash.warnings:
        badge = f"{len(dash.warnings)}提醒"

    return PluginPreview(
        primary=primary,
        secondary=secondary,
        badge=badge,
        secondary_tone=tone,
        color_token="wealth",
        emoji="📊",
    )


__all__ = [
    "apply_agent_fundamentals",
    "apply_agent_holding_fixes",
    "average_monthly_expense",
    "build_agent_snapshot",
    "build_briefing_read",
    "build_config_read",
    "build_decision_read",
    "build_holding_read",
    "build_watch_read",
    "compute_dashboard",
    "generate_briefing_with_family_ai",
    "get_or_init_config",
    "list_briefings",
    "list_decisions",
    "list_holdings",
    "list_watchlist",
    "preview_hook",
    "publish_briefing",
    "record_agent_trade",
]
