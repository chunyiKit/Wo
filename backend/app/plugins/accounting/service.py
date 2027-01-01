"""Accounting business logic — month aggregation, budget, and the home preview."""

from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import Date, Integer, cast, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.models.plugin import InstalledPlugin
from app.plugins.accounting.models import (
    AnnualSummaryRead,
    Budget,
    CategorySummaryItem,
    MonthlySummaryItem,
    Transaction,
    TransactionRead,
)
from app.plugins.registry import BackgroundTrend, PluginPreview, TrendPoint
from app.services.membership import MemberInfo, author_avatar_url, historical_member_info

# Below this fraction of budget remaining the card warns; below the second it
# alarms. Matches the product spec: <40% yellow, <10% red.
_WARNING_RATIO = 0.4
_DANGER_RATIO = 0.1
_SHANGHAI = ZoneInfo("Asia/Shanghai")


async def recent_daily_expenses(
    session: AsyncSession, family_id: UUID, *, now: datetime | None = None
) -> BackgroundTrend:
    """Seven Beijing calendar days including today; missing days remain zero."""
    today = (now or datetime.now(UTC)).astimezone(_SHANGHAI).date()
    first = today - timedelta(days=6)
    start = datetime.combine(first, time.min, _SHANGHAI).astimezone(UTC)
    end = datetime.combine(today + timedelta(days=1), time.min, _SHANGHAI).astimezone(UTC)
    day = cast(func.timezone("Asia/Shanghai", Transaction.created_at), Date)
    stmt = (
        select(day, func.sum(Transaction.amount))
        .where(
            Transaction.family_id == family_id,
            Transaction.created_at >= start,
            Transaction.created_at < end,
        )
        .group_by(day)
    )
    totals = dict((await session.execute(stmt)).all())
    return BackgroundTrend(
        label="近7天每日支出",
        unit="元",
        points=[
            TrendPoint(date=day, value=totals.get(day, Decimal(0)))
            for day in (first + timedelta(days=i) for i in range(7))
        ],
    )


def _local_today() -> date:
    """Current Beijing calendar date."""
    return datetime.now(_SHANGHAI).date()


def month_bounds(year: int, month: int) -> tuple[datetime, datetime]:
    """[start, end) UTC instants spanning the given Beijing calendar month."""
    start = datetime(year, month, 1, tzinfo=_SHANGHAI).astimezone(UTC)
    end = (
        datetime(year + 1, 1, 1, tzinfo=_SHANGHAI).astimezone(UTC)
        if month == 12
        else datetime(year, month + 1, 1, tzinfo=_SHANGHAI).astimezone(UTC)
    )
    return start, end


def year_bounds(year: int) -> tuple[datetime, datetime]:
    """[start, end) UTC instants spanning the given Beijing calendar year."""
    start, _ = month_bounds(year, 1)
    _, end = month_bounds(year, 12)
    return start, end


async def month_total(
    session: AsyncSession,
    family_id: UUID,
    year: int | None = None,
    month: int | None = None,
) -> Decimal:
    """Sum of this family's expenses in the given month (defaults to current).

    Includes 预算外 (exclude_from_budget) expenses — this is 本月支出 as shown on
    the card, not the amount deducted from the budget.
    """
    today = _local_today()
    start, end = month_bounds(year or today.year, month or today.month)
    stmt = select(func.coalesce(func.sum(Transaction.amount), 0)).where(
        Transaction.family_id == family_id,
        Transaction.created_at >= start,
        Transaction.created_at < end,
    )
    return Decimal((await session.execute(stmt)).scalar_one())


async def month_excluded_total(
    session: AsyncSession,
    family_id: UUID,
    year: int | None = None,
    month: int | None = None,
) -> Decimal:
    """Sum of this month's 不计入预算 expenses (预算外支出).

    预算内支出 = month_total - month_excluded_total，预算只扣预算内部分。
    """
    today = _local_today()
    start, end = month_bounds(year or today.year, month or today.month)
    stmt = select(func.coalesce(func.sum(Transaction.amount), 0)).where(
        Transaction.family_id == family_id,
        Transaction.created_at >= start,
        Transaction.created_at < end,
        Transaction.exclude_from_budget.is_(True),
    )
    return Decimal((await session.execute(stmt)).scalar_one())


async def annual_summary(
    session: AsyncSession,
    family_id: UUID,
    year: int | None = None,
    *,
    today: date | None = None,
) -> AnnualSummaryRead:
    """Aggregate a family's full-year spending, monthly breakdown, and budget progress.

    Uses Beijing calendar boundaries (`Asia/Shanghai`) so monthly buckets and annual
    totals stay bit-for-bit aligned with `month_bounds` and `recent_daily_expenses`.
    """
    ref_today = today or _local_today()
    target_year = year or ref_today.year
    start, end = year_bounds(target_year)

    local_ts = func.timezone("Asia/Shanghai", Transaction.created_at)
    month_expr = cast(func.extract("month", local_ts), Integer)
    month_stmt = (
        select(
            month_expr,
            Transaction.exclude_from_budget,
            func.coalesce(func.sum(Transaction.amount), 0),
            func.count(Transaction.id),
        )
        .where(
            Transaction.family_id == family_id,
            Transaction.created_at >= start,
            Transaction.created_at < end,
        )
        .group_by(month_expr, Transaction.exclude_from_budget)
    )
    month_rows = (await session.execute(month_stmt)).all()

    monthly_budgeted: dict[int, Decimal] = {m: Decimal(0) for m in range(1, 13)}
    monthly_excluded: dict[int, Decimal] = {m: Decimal(0) for m in range(1, 13)}
    monthly_counts: dict[int, int] = {m: 0 for m in range(1, 13)}
    for m_raw, is_excluded, amount_raw, cnt_raw in month_rows:
        m = int(m_raw)
        if not 1 <= m <= 12:
            continue
        amount = Decimal(amount_raw)
        if is_excluded:
            monthly_excluded[m] += amount
        else:
            monthly_budgeted[m] += amount
        monthly_counts[m] += int(cnt_raw)

    cat_stmt = (
        select(
            Transaction.category,
            Transaction.exclude_from_budget,
            func.coalesce(func.sum(Transaction.amount), 0),
            func.count(Transaction.id),
        )
        .where(
            Transaction.family_id == family_id,
            Transaction.created_at >= start,
            Transaction.created_at < end,
        )
        .group_by(Transaction.category, Transaction.exclude_from_budget)
    )
    cat_rows = (await session.execute(cat_stmt)).all()

    cat_budgeted: dict[str, Decimal] = {}
    cat_excluded: dict[str, Decimal] = {}
    cat_counts: dict[str, int] = {}
    for code, is_excluded, amount_raw, cnt_raw in cat_rows:
        amount = Decimal(amount_raw)
        cat_budgeted.setdefault(code, Decimal(0))
        cat_excluded.setdefault(code, Decimal(0))
        cat_counts.setdefault(code, 0)
        if is_excluded:
            cat_excluded[code] += amount
        else:
            cat_budgeted[code] += amount
        cat_counts[code] += int(cnt_raw)

    year_expr = cast(func.extract("year", local_ts), Integer)
    years_stmt = (
        select(year_expr)
        .where(Transaction.family_id == family_id)
        .group_by(year_expr)
    )
    recorded_years = {int(y) for y in (await session.execute(years_stmt)).scalars().all()}
    available_years = sorted(recorded_years | {ref_today.year, target_year}, reverse=True)

    monthly_budget = await get_budget(session, family_id)
    annual_budget = (monthly_budget * 12) if monthly_budget is not None else None

    months: list[MonthlySummaryItem] = []
    for m in range(1, 13):
        budgeted = monthly_budgeted[m]
        excluded = monthly_excluded[m]
        total = budgeted + excluded
        remaining = (monthly_budget - budgeted) if monthly_budget is not None else None
        months.append(
            MonthlySummaryItem(
                month=m,
                total=total,
                budgeted_total=budgeted,
                excluded_total=excluded,
                remaining=remaining,
                count=monthly_counts[m],
            )
        )

    categories = sorted(
        (
            CategorySummaryItem(
                category=code,
                total=cat_budgeted[code] + cat_excluded[code],
                budgeted_total=cat_budgeted[code],
                excluded_total=cat_excluded[code],
                count=cat_counts[code],
            )
            for code in cat_counts
        ),
        key=lambda item: (-item.total, item.category),
    )

    budgeted_total = sum((m.budgeted_total for m in months), Decimal(0))
    excluded_total = sum((m.excluded_total for m in months), Decimal(0))
    year_total = budgeted_total + excluded_total
    annual_remaining = (annual_budget - budgeted_total) if annual_budget is not None else None
    transaction_count = sum(m.count for m in months)
    active_months = sum(1 for m in months if m.count > 0)
    monthly_average = (
        (year_total / Decimal(active_months)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if active_months > 0
        else Decimal(0)
    )
    if monthly_budget is not None and monthly_budget > 0:
        over_budget_months = sum(
            1 for m in months if m.count > 0 and m.budgeted_total > monthly_budget
        )
        within_budget_months = sum(
            1 for m in months if m.count > 0 and m.budgeted_total <= monthly_budget
        )
    else:
        over_budget_months = 0
        within_budget_months = 0

    return AnnualSummaryRead(
        year=target_year,
        year_total=year_total,
        budgeted_total=budgeted_total,
        excluded_total=excluded_total,
        monthly_budget=monthly_budget,
        annual_budget=annual_budget,
        remaining=annual_remaining,
        transaction_count=transaction_count,
        active_months=active_months,
        monthly_average=monthly_average,
        over_budget_months=over_budget_months,
        within_budget_months=within_budget_months,
        months=months,
        categories=categories,
        available_years=available_years,
    )


async def get_budget(session: AsyncSession, family_id: UUID) -> Decimal | None:
    """The family's recurring monthly budget, or None if unset."""
    row = await session.get(Budget, family_id)
    return row.monthly_amount if row is not None else None


def build_read(row: Transaction, members: dict[UUID, MemberInfo]) -> TransactionRead:
    """Serialize a row, injecting recorder display info (immutable copy)."""
    read = TransactionRead.model_validate(row, from_attributes=True)
    info = historical_member_info(members, row.created_by)
    return read.model_copy(
        update={
            "creator_name": info.name if info else None,
            "creator_emoji": info.emoji if info else None,
            "creator_avatar_url": author_avatar_url(
                row.family_id, row.created_by, info
            ),
        }
    )


def _fmt(amount: Decimal) -> str:
    """Render money for the card, dropping a trailing .00 for whole amounts."""
    quantized = amount.quantize(Decimal("0.01"))
    if quantized == quantized.to_integral_value():
        return f"¥{int(quantized)}"
    return f"¥{quantized}"


async def preview_hook(
    session: AsyncSession, ip: InstalledPlugin, _viewer_id: UUID | None = None
) -> PluginPreview:
    """Render the home card for the accounting widget.

    A compact (2×1) card shows only this month's total; a standard (2×2) card
    also shows the remaining budget, whose number turns yellow below 40% and
    red below 10% of budget.
    """
    total = await month_total(session, ip.family_id)
    trend = await recent_daily_expenses(session, ip.family_id)

    if ip.ch <= 1:
        return PluginPreview(
            primary=_fmt(total),
            secondary="本月支出",
            color_token="money",
            emoji="💰",
            background_trend=trend,
        )

    budget = await get_budget(session, ip.family_id)
    if budget is None or budget <= 0:
        return PluginPreview(
            primary=_fmt(total),
            secondary="未设预算",
            color_token="money",
            emoji="💰",
            background_trend=trend,
        )

    # 预算只扣预算内支出；预算外（exclude_from_budget）不参与扣减。
    excluded = await month_excluded_total(session, ip.family_id)
    budgeted = total - excluded
    remaining = budget - budgeted
    ratio = float(remaining / budget)
    tone: str | None = None
    if ratio < _DANGER_RATIO:
        tone = "danger"
    elif ratio < _WARNING_RATIO:
        tone = "warning"

    return PluginPreview(
        primary=_fmt(total),
        secondary=f"剩余 {_fmt(remaining)}",
        secondary_tone=tone,
        color_token="money",
        emoji="💰",
        background_trend=trend,
    )
