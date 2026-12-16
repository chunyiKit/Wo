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
    legacy_holdings = [
        {
            "name": h.name,
            "code": h.code,
            "channel": h.channel,
            "share_class": h.share_class,
            "market_value": str(h.market_value),
            "holding_pnl": str(h.holding_pnl),
            "pnl_pct": str(_q2(h.holding_pnl / h.cost_basis * _HUNDRED))
            if h.cost_basis > _ZERO
            else None,
            "exit_target_note": h.exit_target_note,
            "auto_dca_active": h.auto_dca_active,
        }
        for h in holdings
        if h.bucket == LEGACY_EXIT_BUCKET
    ]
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
        payday_plan=dash.payday_plan,
        watchlist=[build_watch_read(w) for w in watch_items],
        legacy_holdings=legacy_holdings,
        config=dash.config,
    )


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
    if dash.warnings:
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
]
