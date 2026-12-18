"""Family wealth (家庭理财) plugin tables and request/response schemas.

Five family-shared resources (isolation key = `family_id`):

- `WealthConfig` (`wealth_configs`): one row per family — editable core asset
  allocation targets (percentages summing to 100), safety-cushion parameters,
  monthly invest ratio, rebalance drift threshold, QDII premium redline, and
  5-level valuation percentile cutoffs.
- `WealthHolding` (`wealth_holdings`): individual ETF / fund / bond / stock
  holdings across channels (broker / alipay / bank / other), grouped into core
  asset buckets plus two special buckets (`legacy_exit` for legacy sector ETFs
  being phased out, and `satellite_isolated` for isolated single-stock play).
- `WealthWatchItem` (`wealth_watchlist`): tracked ETFs/indices whose latest
  quotes, PE/PB 10Y percentiles, ERP, 250-day MA deviation, QDII premium rate,
  and 5-level traffic-light signals are updated daily.
- `WealthBriefing` (`wealth_briefings`): structured macro/news AI briefings
  pushed from the user's Antigravity agent (Gemini 4 Neon) or generated via the
  family's configured text AI fallback.
- `WealthDecision` (`wealth_decisions`): family investment execution & review
  log linked optionally to a briefing or holding.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field as PydanticField
from sqlalchemy import JSON, Column, DateTime, Numeric, Text
from sqlmodel import Field, SQLModel

from app.core.ids import new_uuid7

MAX_NAME_LEN = 60
MAX_CODE_LEN = 20
MAX_NOTE_LEN = 300
MAX_TITLE_LEN = 120

ChannelKind = Literal["broker", "alipay", "bank", "other"]
CHANNEL_KINDS: tuple[str, ...] = ("broker", "alipay", "bank", "other")

ShareClassKind = Literal["etf", "class_a", "class_c", "bond", "stock", "cash"]
SHARE_CLASS_KINDS: tuple[str, ...] = ("etf", "class_a", "class_c", "bond", "stock", "cash")

ValuationKind = Literal["cn_index", "dividend_index", "qdii_index", "gold", "legacy_sector"]
VALUATION_KINDS: tuple[str, ...] = (
    "cn_index",
    "dividend_index",
    "qdii_index",
    "gold",
    "legacy_sector",
)

SignalLevel = Literal["deep_green", "light_green", "yellow", "orange", "red", "neutral"]
SIGNAL_LEVELS: tuple[str, ...] = (
    "deep_green",
    "light_green",
    "yellow",
    "orange",
    "red",
    "neutral",
)

DecisionAction = Literal["buy", "dca", "sell", "rebalance", "swap", "hold"]
DECISION_ACTIONS: tuple[str, ...] = ("buy", "dca", "sell", "rebalance", "swap", "hold")

BriefingSource = Literal["antigravity_agent", "family_ai", "manual"]
BRIEFING_SOURCES: tuple[str, ...] = ("antigravity_agent", "family_ai", "manual")

FundamentalStatus = Literal["healthy", "watch", "deteriorating"]
FUNDAMENTAL_STATUSES: tuple[str, ...] = ("healthy", "watch", "deteriorating")

HoldingAlertKind = Literal[
    "take_profit",
    "valuation_take_profit",
    "rebalance_take_profit",
    "drawdown_checkup",
    "stop_loss",
]

LEGACY_EXIT_BUCKET = "legacy_exit"
SATELLITE_ISOLATED_BUCKET = "satellite_isolated"
SPECIAL_BUCKETS: frozenset[str] = frozenset({LEGACY_EXIT_BUCKET, SATELLITE_ISOLATED_BUCKET})


def _money_col(*, nullable: bool = False) -> Column:
    return Column(Numeric(14, 2), nullable=nullable)


def _metric_col(*, precision: int = 12, scale: int = 4, nullable: bool = True) -> Column:
    return Column(Numeric(precision, scale), nullable=nullable)


def _json_col() -> Column:
    return Column(JSON, nullable=False)


def _default_target_allocations() -> list[dict[str, Any]]:
    return [
        {"code": "fixed_income", "label": "稳健固收底仓", "target_pct": 35, "emoji": "🛡️"},
        {"code": "cn_broad", "label": "A股核心宽基", "target_pct": 30, "emoji": "📈"},
        {"code": "dividend_fcf", "label": "红利/现金流防御", "target_pct": 15, "emoji": "💵"},
        {"code": "overseas_broad", "label": "海外核心宽基", "target_pct": 10, "emoji": "🌍"},
        {"code": "gold", "label": "黄金避险仓", "target_pct": 10, "emoji": "🥇"},
    ]


def _default_valuation_thresholds() -> dict[str, int]:
    return {
        "deep_green_max": 20,
        "light_green_max": 40,
        "yellow_max": 70,
        "orange_max": 80,
        "erp_high_min": 80,
    }


# ── Shared JSON sub-schemas ───────────────────────────────────────────────────


class BucketTarget(BaseModel):
    code: str = PydanticField(min_length=1, max_length=24)
    label: str = PydanticField(min_length=1, max_length=32)
    target_pct: Decimal = PydanticField(ge=Decimal("0"), le=Decimal("100"))
    emoji: str = PydanticField(default="📦", max_length=16)


class ValuationThresholds(BaseModel):
    deep_green_max: int = PydanticField(default=20, ge=5, le=40)
    light_green_max: int = PydanticField(default=40, ge=15, le=60)
    yellow_max: int = PydanticField(default=70, ge=40, le=85)
    orange_max: int = PydanticField(default=80, ge=55, le=95)
    erp_high_min: int = PydanticField(default=80, ge=50, le=95)


# ── Config (one row per family) ───────────────────────────────────────────────


class WealthConfig(SQLModel, table=True):
    __tablename__ = "wealth_configs"

    family_id: UUID = Field(
        foreign_key="families.id",
        ondelete="CASCADE",
        primary_key=True,
    )
    emergency_fund_target: Decimal = Field(
        default=Decimal("200000.00"),
        sa_column=_money_col(),
    )
    living_expense_months: int = Field(default=6, ge=0, le=36)
    monthly_invest_ratio: Decimal = Field(
        default=Decimal("1.00"),
        sa_column=Column(Numeric(5, 2), nullable=False),
    )
    rebalance_drift_pct: Decimal = Field(
        default=Decimal("5.00"),
        sa_column=Column(Numeric(5, 2), nullable=False),
    )
    qdii_max_premium_pct: Decimal = Field(
        default=Decimal("2.50"),
        sa_column=Column(Numeric(5, 2), nullable=False),
    )
    target_allocations: list[dict[str, Any]] = Field(
        default_factory=_default_target_allocations,
        sa_column=_json_col(),
    )
    valuation_thresholds: dict[str, Any] = Field(
        default_factory=_default_valuation_thresholds,
        sa_column=_json_col(),
    )
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    updated_by: UUID | None = Field(
        default=None,
        foreign_key="users.id",
        ondelete="SET NULL",
        nullable=True,
    )


class WealthConfigUpdate(BaseModel):
    emergency_fund_target: Decimal | None = PydanticField(default=None, ge=Decimal("0"))
    living_expense_months: int | None = PydanticField(default=None, ge=0, le=36)
    monthly_invest_ratio: Decimal | None = PydanticField(
        default=None, ge=Decimal("0"), le=Decimal("1")
    )
    rebalance_drift_pct: Decimal | None = PydanticField(
        default=None, ge=Decimal("1"), le=Decimal("30")
    )
    qdii_max_premium_pct: Decimal | None = PydanticField(
        default=None, ge=Decimal("0.5"), le=Decimal("20")
    )
    target_allocations: list[BucketTarget] | None = None
    valuation_thresholds: ValuationThresholds | None = None


class WealthConfigRead(BaseModel):
    emergency_fund_target: Decimal
    living_expense_months: int
    monthly_invest_ratio: Decimal
    rebalance_drift_pct: Decimal
    qdii_max_premium_pct: Decimal
    target_allocations: list[BucketTarget]
    valuation_thresholds: ValuationThresholds
    updated_at: datetime


# ── Holdings ──────────────────────────────────────────────────────────────────


class WealthHoldingBase(SQLModel):
    name: str = Field(max_length=MAX_NAME_LEN)
    code: str | None = Field(default=None, max_length=MAX_CODE_LEN)
    channel: str = Field(default="broker", max_length=16)
    share_class: str = Field(default="etf", max_length=16)
    bucket: str = Field(default="cn_broad", max_length=32)
    owner_label: str | None = Field(default=None, max_length=24)
    market_value: Decimal = Field(sa_column=_money_col())
    cost_basis: Decimal = Field(default=Decimal("0.00"), sa_column=_money_col())
    holding_pnl: Decimal = Field(default=Decimal("0.00"), sa_column=_money_col())
    shares: Decimal | None = Field(default=None, sa_column=_metric_col(precision=16, scale=4))
    unit_cost: Decimal | None = Field(default=None, sa_column=_metric_col(precision=12, scale=4))
    current_price: Decimal | None = Field(
        default=None, sa_column=_metric_col(precision=12, scale=4)
    )
    exit_target_note: str | None = Field(default=None, max_length=MAX_NOTE_LEN)
    auto_dca_active: bool = Field(default=False)
    take_profit_pct: Decimal | None = Field(
        default=None, sa_column=_metric_col(precision=8, scale=2)
    )
    stop_loss_pct: Decimal | None = Field(
        default=None, sa_column=_metric_col(precision=8, scale=2)
    )
    fundamental_status: str = Field(default="healthy", max_length=16)
    fundamental_note: str | None = Field(default=None, max_length=MAX_NOTE_LEN)
    fundamental_updated_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )


class WealthHolding(WealthHoldingBase, table=True):
    __tablename__ = "wealth_holdings"

    id: UUID = Field(default_factory=new_uuid7, primary_key=True)
    family_id: UUID = Field(
        foreign_key="families.id",
        ondelete="CASCADE",
        index=True,
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False, index=True),
    )
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    created_by: UUID | None = Field(
        default=None,
        foreign_key="users.id",
        ondelete="SET NULL",
        nullable=True,
    )


class WealthHoldingCreate(BaseModel):
    name: str = PydanticField(min_length=1, max_length=MAX_NAME_LEN)
    code: str | None = PydanticField(default=None, max_length=MAX_CODE_LEN)
    channel: ChannelKind = "broker"
    share_class: ShareClassKind = "etf"
    bucket: str = PydanticField(default="cn_broad", min_length=1, max_length=32)
    owner_label: str | None = PydanticField(default=None, max_length=24)
    market_value: Decimal = PydanticField(ge=Decimal("0"))
    cost_basis: Decimal | None = PydanticField(default=None, ge=Decimal("0"))
    holding_pnl: Decimal = Decimal("0.00")
    shares: Decimal | None = PydanticField(default=None, ge=Decimal("0"))
    unit_cost: Decimal | None = PydanticField(default=None, ge=Decimal("0"))
    current_price: Decimal | None = PydanticField(default=None, ge=Decimal("0"))
    exit_target_note: str | None = PydanticField(default=None, max_length=MAX_NOTE_LEN)
    auto_dca_active: bool = False
    take_profit_pct: Decimal | None = PydanticField(
        default=None, ge=Decimal("-50"), le=Decimal("500")
    )
    stop_loss_pct: Decimal | None = PydanticField(
        default=None, ge=Decimal("-90"), le=Decimal("0")
    )
    fundamental_status: FundamentalStatus = "healthy"
    fundamental_note: str | None = PydanticField(default=None, max_length=MAX_NOTE_LEN)


class WealthHoldingUpdate(BaseModel):
    name: str | None = PydanticField(default=None, min_length=1, max_length=MAX_NAME_LEN)
    code: str | None = PydanticField(default=None, max_length=MAX_CODE_LEN)
    channel: ChannelKind | None = None
    share_class: ShareClassKind | None = None
    bucket: str | None = PydanticField(default=None, min_length=1, max_length=32)
    owner_label: str | None = PydanticField(default=None, max_length=24)
    market_value: Decimal | None = PydanticField(default=None, ge=Decimal("0"))
    cost_basis: Decimal | None = PydanticField(default=None, ge=Decimal("0"))
    holding_pnl: Decimal | None = None
    shares: Decimal | None = PydanticField(default=None, ge=Decimal("0"))
    unit_cost: Decimal | None = PydanticField(default=None, ge=Decimal("0"))
    current_price: Decimal | None = PydanticField(default=None, ge=Decimal("0"))
    exit_target_note: str | None = PydanticField(default=None, max_length=MAX_NOTE_LEN)
    auto_dca_active: bool | None = None
    take_profit_pct: Decimal | None = PydanticField(
        default=None, ge=Decimal("-50"), le=Decimal("500")
    )
    stop_loss_pct: Decimal | None = PydanticField(
        default=None, ge=Decimal("-90"), le=Decimal("0")
    )
    fundamental_status: FundamentalStatus | None = None
    fundamental_note: str | None = PydanticField(default=None, max_length=MAX_NOTE_LEN)


class WealthHoldingRead(WealthHoldingBase):
    id: UUID
    family_id: UUID
    pnl_pct: Decimal | None = None
    created_at: datetime
    updated_at: datetime
    created_by: UUID | None = None
    creator_name: str | None = None
    creator_emoji: str | None = None
    creator_avatar_url: str | None = None


class HoldingScanDraft(BaseModel):
    name: str
    code: str | None = None
    channel: ChannelKind = "broker"
    share_class: ShareClassKind = "etf"
    bucket: str = "cn_broad"
    owner_label: str | None = None
    market_value: Decimal
    cost_basis: Decimal
    holding_pnl: Decimal = Decimal("0.00")
    shares: Decimal | None = None
    unit_cost: Decimal | None = None
    current_price: Decimal | None = None
    auto_dca_active: bool = False
    matched_holding_id: UUID | None = None
    matched_holding_name: str | None = None
    previous_market_value: Decimal | None = None


class HoldingScanResult(BaseModel):
    items: list[HoldingScanDraft] = PydanticField(default_factory=list)
    warnings: list[str] = PydanticField(default_factory=list)


class HoldingBatchUpsertItem(WealthHoldingCreate):
    matched_holding_id: UUID | None = None


class HoldingBatchUpsertRequest(BaseModel):
    items: list[HoldingBatchUpsertItem] = PydanticField(min_length=1, max_length=50)


class HoldingBatchUpsertResponse(BaseModel):
    created: int
    updated: int
    holdings: list[WealthHoldingRead]


# ── Watchlist / Valuation Signals ─────────────────────────────────────────────


class WealthWatchItemBase(SQLModel):
    code: str = Field(max_length=MAX_CODE_LEN)
    name: str = Field(max_length=MAX_NAME_LEN)
    bucket: str = Field(default="cn_broad", max_length=32)
    valuation_kind: str = Field(default="cn_index", max_length=24)
    index_code: str | None = Field(default=None, max_length=MAX_CODE_LEN)
    latest_price: Decimal | None = Field(default=None, sa_column=_metric_col(precision=12, scale=4))
    change_pct: Decimal | None = Field(default=None, sa_column=_metric_col(precision=8, scale=2))
    pe: Decimal | None = Field(default=None, sa_column=_metric_col(precision=10, scale=2))
    pe_percentile_10y: Decimal | None = Field(
        default=None, sa_column=_metric_col(precision=6, scale=2)
    )
    pb: Decimal | None = Field(default=None, sa_column=_metric_col(precision=10, scale=2))
    pb_percentile_10y: Decimal | None = Field(
        default=None, sa_column=_metric_col(precision=6, scale=2)
    )
    dividend_yield: Decimal | None = Field(default=None, sa_column=_metric_col(precision=6, scale=2))
    china_10y_yield: Decimal | None = Field(
        default=None, sa_column=_metric_col(precision=6, scale=3)
    )
    erp_pct: Decimal | None = Field(default=None, sa_column=_metric_col(precision=8, scale=2))
    erp_percentile_10y: Decimal | None = Field(
        default=None, sa_column=_metric_col(precision=6, scale=2)
    )
    ma250_deviation_pct: Decimal | None = Field(
        default=None, sa_column=_metric_col(precision=8, scale=2)
    )
    qdii_premium_pct: Decimal | None = Field(
        default=None, sa_column=_metric_col(precision=8, scale=2)
    )
    signal_level: str = Field(default="neutral", max_length=16)
    dca_multiplier: Decimal = Field(
        default=Decimal("1.00"),
        sa_column=Column(Numeric(5, 2), nullable=False),
    )
    signal_reason: str | None = Field(default=None, max_length=240)
    data_source: str | None = Field(default=None, max_length=40)


class WealthWatchItem(WealthWatchItemBase, table=True):
    __tablename__ = "wealth_watchlist"

    id: UUID = Field(default_factory=new_uuid7, primary_key=True)
    family_id: UUID = Field(
        foreign_key="families.id",
        ondelete="CASCADE",
        index=True,
    )
    last_synced_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class WealthWatchCreate(BaseModel):
    code: str = PydanticField(min_length=1, max_length=MAX_CODE_LEN)
    name: str = PydanticField(min_length=1, max_length=MAX_NAME_LEN)
    bucket: str = PydanticField(default="cn_broad", min_length=1, max_length=32)
    valuation_kind: ValuationKind = "cn_index"
    index_code: str | None = PydanticField(default=None, max_length=MAX_CODE_LEN)
    pe: Decimal | None = None
    pe_percentile_10y: Decimal | None = PydanticField(default=None, ge=Decimal("0"), le=Decimal("100"))
    pb: Decimal | None = None
    pb_percentile_10y: Decimal | None = PydanticField(default=None, ge=Decimal("0"), le=Decimal("100"))
    dividend_yield: Decimal | None = None
    china_10y_yield: Decimal | None = None
    erp_percentile_10y: Decimal | None = PydanticField(default=None, ge=Decimal("0"), le=Decimal("100"))
    ma250_deviation_pct: Decimal | None = None
    qdii_premium_pct: Decimal | None = None


class WealthWatchUpdate(BaseModel):
    name: str | None = PydanticField(default=None, min_length=1, max_length=MAX_NAME_LEN)
    bucket: str | None = PydanticField(default=None, min_length=1, max_length=32)
    valuation_kind: ValuationKind | None = None
    index_code: str | None = PydanticField(default=None, max_length=MAX_CODE_LEN)
    latest_price: Decimal | None = None
    change_pct: Decimal | None = None
    pe: Decimal | None = None
    pe_percentile_10y: Decimal | None = PydanticField(default=None, ge=Decimal("0"), le=Decimal("100"))
    pb: Decimal | None = None
    pb_percentile_10y: Decimal | None = PydanticField(default=None, ge=Decimal("0"), le=Decimal("100"))
    dividend_yield: Decimal | None = None
    china_10y_yield: Decimal | None = None
    erp_percentile_10y: Decimal | None = PydanticField(default=None, ge=Decimal("0"), le=Decimal("100"))
    ma250_deviation_pct: Decimal | None = None
    qdii_premium_pct: Decimal | None = None
    data_source: str | None = PydanticField(default=None, max_length=40)


class WealthWatchRead(WealthWatchItemBase):
    id: UUID
    family_id: UUID
    last_synced_at: datetime | None = None
    created_at: datetime


class AgentWatchMetricPatch(BaseModel):
    code: str = PydanticField(min_length=1, max_length=MAX_CODE_LEN)
    pe: Decimal | None = None
    pe_percentile_10y: Decimal | None = PydanticField(default=None, ge=Decimal("0"), le=Decimal("100"))
    pb: Decimal | None = None
    pb_percentile_10y: Decimal | None = PydanticField(default=None, ge=Decimal("0"), le=Decimal("100"))
    dividend_yield: Decimal | None = None
    china_10y_yield: Decimal | None = None
    erp_percentile_10y: Decimal | None = PydanticField(default=None, ge=Decimal("0"), le=Decimal("100"))
    ma250_deviation_pct: Decimal | None = None
    qdii_premium_pct: Decimal | None = None
    data_source: str = "antigravity_agent"


class AgentWatchMetricsRequest(BaseModel):
    items: list[AgentWatchMetricPatch] = PydanticField(min_length=1, max_length=50)


# ── AI Briefings ──────────────────────────────────────────────────────────────


class BriefingNewsItem(BaseModel):
    category: str = PydanticField(max_length=32)
    headline: str = PydanticField(max_length=140)
    impact: str = PydanticField(max_length=300)
    source: str | None = PydanticField(default=None, max_length=60)


class BriefingActionItem(BaseModel):
    bucket: str = PydanticField(max_length=32)
    action: str = PydanticField(max_length=40)
    amount_hint: str | None = PydanticField(default=None, max_length=60)
    reason: str = PydanticField(max_length=300)
    priority: Literal["high", "medium", "low"] = "medium"


class WealthBriefing(SQLModel, table=True):
    __tablename__ = "wealth_briefings"

    id: UUID = Field(default_factory=new_uuid7, primary_key=True)
    family_id: UUID = Field(
        foreign_key="families.id",
        ondelete="CASCADE",
        index=True,
    )
    period_label: str = Field(max_length=40)
    title: str = Field(max_length=MAX_TITLE_LEN)
    market_temperature: str = Field(default="neutral", max_length=16)
    summary: str = Field(sa_column=Column(Text, nullable=False))
    news_highlights: list[dict[str, Any]] = Field(default_factory=list, sa_column=_json_col())
    action_items: list[dict[str, Any]] = Field(default_factory=list, sa_column=_json_col())
    legacy_exit_notes: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    risk_warnings: list[str] = Field(default_factory=list, sa_column=_json_col())
    raw_markdown: str = Field(default="", sa_column=Column(Text, nullable=False))
    model_name: str = Field(default="Gemini 4 Neon", max_length=60)
    source: str = Field(default="antigravity_agent", max_length=24)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False, index=True),
    )
    created_by: UUID | None = Field(
        default=None,
        foreign_key="users.id",
        ondelete="SET NULL",
        nullable=True,
    )


class WealthBriefingCreate(BaseModel):
    period_label: str = PydanticField(min_length=1, max_length=40)
    title: str = PydanticField(min_length=1, max_length=MAX_TITLE_LEN)
    market_temperature: SignalLevel = "neutral"
    summary: str = PydanticField(min_length=1)
    news_highlights: list[BriefingNewsItem] = PydanticField(default_factory=list)
    action_items: list[BriefingActionItem] = PydanticField(default_factory=list)
    legacy_exit_notes: str | None = None
    risk_warnings: list[str] = PydanticField(default_factory=list)
    raw_markdown: str = ""
    model_name: str = PydanticField(default="Gemini 4 Neon", max_length=60)
    source: BriefingSource = "antigravity_agent"
    notify: bool = True


class WealthBriefingRead(BaseModel):
    id: UUID
    family_id: UUID
    period_label: str
    title: str
    market_temperature: str
    summary: str
    news_highlights: list[BriefingNewsItem]
    action_items: list[BriefingActionItem]
    legacy_exit_notes: str | None = None
    risk_warnings: list[str]
    raw_markdown: str
    model_name: str
    source: str
    created_at: datetime
    created_by: UUID | None = None
    creator_name: str | None = None
    creator_emoji: str | None = None
    creator_avatar_url: str | None = None


# ── Decisions Log ─────────────────────────────────────────────────────────────


class WealthDecision(SQLModel, table=True):
    __tablename__ = "wealth_decisions"

    id: UUID = Field(default_factory=new_uuid7, primary_key=True)
    family_id: UUID = Field(
        foreign_key="families.id",
        ondelete="CASCADE",
        index=True,
    )
    briefing_id: UUID | None = Field(
        default=None,
        foreign_key="wealth_briefings.id",
        ondelete="SET NULL",
        nullable=True,
    )
    holding_id: UUID | None = Field(
        default=None,
        foreign_key="wealth_holdings.id",
        ondelete="SET NULL",
        nullable=True,
    )
    action_type: str = Field(max_length=16)
    target_name: str = Field(max_length=MAX_NAME_LEN)
    amount: Decimal = Field(default=Decimal("0.00"), sa_column=_money_col())
    rationale: str = Field(max_length=500)
    snapshot_signal: str | None = Field(default=None, max_length=20)
    executed_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False, index=True),
    )
    created_by: UUID | None = Field(
        default=None,
        foreign_key="users.id",
        ondelete="SET NULL",
        nullable=True,
    )


class WealthDecisionCreate(BaseModel):
    briefing_id: UUID | None = None
    holding_id: UUID | None = None
    action_type: DecisionAction = "dca"
    target_name: str = PydanticField(min_length=1, max_length=MAX_NAME_LEN)
    amount: Decimal = PydanticField(default=Decimal("0.00"), ge=Decimal("0"))
    rationale: str = PydanticField(min_length=1, max_length=500)
    snapshot_signal: SignalLevel | None = None
    executed_at: datetime | None = None


class WealthDecisionRead(BaseModel):
    id: UUID
    family_id: UUID
    briefing_id: UUID | None = None
    holding_id: UUID | None = None
    action_type: str
    target_name: str
    amount: Decimal
    rationale: str
    snapshot_signal: str | None = None
    executed_at: datetime
    created_by: UUID | None = None
    creator_name: str | None = None
    creator_emoji: str | None = None
    creator_avatar_url: str | None = None


# ── Computed Dashboard & Agent Snapshot ───────────────────────────────────────


class BucketBreakdownRead(BaseModel):
    code: str
    label: str
    emoji: str
    target_pct: Decimal
    actual_value: Decimal
    actual_pct: Decimal
    drift_pct: Decimal
    holding_count: int
    total_pnl: Decimal
    needs_rebalance: bool
    signal_level: str = "neutral"


class HoldingWarningRead(BaseModel):
    kind: Literal["duplicate", "class_c_fee", "legacy_dca_active"]
    severity: Literal["info", "warning"]
    title: str
    detail: str


class HoldingAlertRead(BaseModel):
    """Fundamental-aware take-profit / drawdown checkup / stop-loss alert."""

    kind: HoldingAlertKind
    severity: Literal["success", "warning", "danger"]
    holding_id: UUID | None = None
    holding_name: str
    bucket: str
    pnl_pct: Decimal | None = None
    fundamental_status: str = "healthy"
    title: str
    detail: str
    suggested_action: str


class AgentTradeRequest(BaseModel):
    """Record a real buy/dca/sell/swap executed by the user via Antigravity chat."""

    action_type: DecisionAction = "dca"
    holding_id: UUID | None = None
    code: str | None = PydanticField(default=None, max_length=MAX_CODE_LEN)
    name: str = PydanticField(min_length=1, max_length=MAX_NAME_LEN)
    channel: ChannelKind = "broker"
    share_class: ShareClassKind = "etf"
    bucket: str = PydanticField(default="cn_broad", min_length=1, max_length=32)
    owner_label: str | None = PydanticField(default=None, max_length=24)
    amount: Decimal = PydanticField(gt=Decimal("0"))
    shares_delta: Decimal | None = PydanticField(default=None, gt=Decimal("0"))
    price: Decimal | None = PydanticField(default=None, gt=Decimal("0"))
    briefing_id: UUID | None = None
    rationale: str = PydanticField(min_length=1, max_length=500)
    snapshot_signal: SignalLevel | None = None
    fundamental_status: FundamentalStatus | None = None
    fundamental_note: str | None = PydanticField(default=None, max_length=MAX_NOTE_LEN)
    take_profit_pct: Decimal | None = None
    stop_loss_pct: Decimal | None = None
    executed_at: datetime | None = None
    notify: bool = False


class AgentTradeResponse(BaseModel):
    holding: WealthHoldingRead
    decision: WealthDecisionRead
    created_holding: bool


class AgentFundamentalPatch(BaseModel):
    holding_id: UUID | None = None
    code: str | None = None
    name_contains: str | None = None
    bucket: str | None = None
    fundamental_status: FundamentalStatus
    fundamental_note: str = PydanticField(min_length=1, max_length=MAX_NOTE_LEN)
    take_profit_pct: Decimal | None = None
    stop_loss_pct: Decimal | None = None


class AgentFundamentalsRequest(BaseModel):
    items: list[AgentFundamentalPatch] = PydanticField(min_length=1, max_length=50)


class AgentHoldingFixItem(BaseModel):
    holding_id: UUID
    name: str | None = None
    bucket: str | None = None
    market_value: Decimal | None = None
    holding_pnl: Decimal | None = None
    cost_basis: Decimal | None = None
    auto_dca_active: bool | None = None
    take_profit_pct: Decimal | None = None
    stop_loss_pct: Decimal | None = None
    fundamental_status: FundamentalStatus | None = None
    fundamental_note: str | None = None
    exit_target_note: str | None = None


class AgentHoldingFixRequest(BaseModel):
    items: list[AgentHoldingFixItem] = PydanticField(min_length=1, max_length=50)


class PaydayAllocationItem(BaseModel):
    bucket: str
    label: str
    emoji: str
    suggested_amount: Decimal
    signal_level: str
    reason: str


class PaydayPlanRead(BaseModel):
    monthly_surplus: Decimal
    investable_amount: Decimal
    safety_top_up: Decimal
    allocations: list[PaydayAllocationItem] = PydanticField(default_factory=list)
    note: str = ""


class WealthDashboardRead(BaseModel):
    # Portfolio totals.
    core_total_value: Decimal
    core_total_cost: Decimal
    core_total_pnl: Decimal
    core_pnl_pct: Decimal | None = None
    legacy_exit_value: Decimal
    legacy_exit_pnl: Decimal
    satellite_value: Decimal
    satellite_pnl: Decimal
    grand_total_value: Decimal
    grand_total_pnl: Decimal

    # Cross-plugin safety cushion & cashflow (linked with accounting + retirement).
    avg_monthly_expense: Decimal
    safety_cushion_target: Decimal
    available_liquid_deposit: Decimal
    safety_cushion_covered: bool
    safety_cushion_shortfall: Decimal
    monthly_income: Decimal
    monthly_debt: Decimal
    monthly_surplus: Decimal
    accounting_installed: bool = False
    retirement_installed: bool = False

    # Penetrated breakdown + payday plan + warnings + fundamental alerts + latest briefing.
    buckets: list[BucketBreakdownRead] = PydanticField(default_factory=list)
    warnings: list[HoldingWarningRead] = PydanticField(default_factory=list)
    holding_alerts: list[HoldingAlertRead] = PydanticField(default_factory=list)
    payday_plan: PaydayPlanRead
    market_temperature: str = "neutral"
    latest_briefing: WealthBriefingRead | None = None
    watchlist_count: int = 0
    holding_count: int = 0
    config: WealthConfigRead


class WealthAgentSnapshot(BaseModel):
    """Sanitized family portfolio + valuation snapshot for Mac Antigravity agent."""

    generated_at: datetime
    family_id: UUID
    market_temperature: str
    safety_cushion_target: Decimal
    available_liquid_deposit: Decimal
    safety_cushion_covered: bool
    safety_cushion_shortfall: Decimal
    avg_monthly_expense: Decimal
    monthly_surplus: Decimal
    core_total_value: Decimal
    core_total_pnl: Decimal
    core_pnl_pct: Decimal | None = None
    legacy_exit_value: Decimal
    legacy_exit_pnl: Decimal
    satellite_value: Decimal
    buckets: list[BucketBreakdownRead]
    warnings: list[HoldingWarningRead]
    holding_alerts: list[HoldingAlertRead] = PydanticField(default_factory=list)
    payday_plan: PaydayPlanRead
    watchlist: list[WealthWatchRead]
    holdings: list[dict[str, Any]] = PydanticField(default_factory=list)
    legacy_holdings: list[dict[str, Any]]
    config: WealthConfigRead
