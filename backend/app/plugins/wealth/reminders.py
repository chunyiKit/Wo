"""Background market valuation sync and signal alert loop for 家庭理财 (wealth).

Follows the exact pattern used by `retirement/reminders.py` and
`expiry/reminders.py`:
- `check_wealth_sync` runs one pass across all families with the wealth plugin
  installed and enabled;
- Refreshes ETF quotes, IOPV-based QDII premium rates, 250D MA deviations, and
  China 10Y treasury yield, then re-evaluates traffic-light signals;
- Emits deduplicated family notifications (at most once per day per code/kind)
  when a core asset enters `deep_green` or a QDII ETF exceeds its premium redline.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.core.config import settings
from app.core.database import async_session_maker
from app.models.notification import Notification
from app.models.plugin import InstalledPlugin
from app.plugins.wealth import rules, valuation
from app.plugins.wealth.models import (
    LEGACY_EXIT_BUCKET,
    BucketTarget,
    ValuationThresholds,
    WealthConfig,
    WealthHolding,
    WealthWatchItem,
)
from app.services import notification as notification_service

logger = logging.getLogger(__name__)

SHANGHAI = ZoneInfo("Asia/Shanghai")
WEALTH_PLUGIN_ID = "wealth"
_DEEPLINK = "wo://family/{fid}/plugins/wealth"


async def _families_with_wealth(session: AsyncSession) -> list[UUID]:
    stmt = (
        select(InstalledPlugin.family_id)
        .where(
            InstalledPlugin.plugin_id == WEALTH_PLUGIN_ID,
            InstalledPlugin.enabled.is_(True),
        )
        .distinct()
    )
    return list((await session.execute(stmt)).scalars().all())


async def _alert_sent_today(
    session: AsyncSession,
    family_id: UUID,
    title: str,
    day_start_utc: datetime,
) -> bool:
    stmt = (
        select(func.count())
        .select_from(Notification)
        .where(
            Notification.family_id == family_id,
            Notification.type == "wealth_signal_alert",
            Notification.title == title,
            Notification.created_at >= day_start_utc,
        )
    )
    return int((await session.execute(stmt)).scalar_one()) > 0


async def sync_family_watchlist(
    session: AsyncSession,
    family_id: UUID,
    *,
    http_client: httpx.AsyncClient | None = None,
    emit_alerts: bool = False,
    now: datetime | None = None,
) -> int:
    """Refresh all watchlist items for one family; returns number of updated rows."""
    cfg = await session.get(WealthConfig, family_id)
    thresholds = (
        ValuationThresholds.model_validate(cfg.valuation_thresholds)
        if cfg is not None
        else ValuationThresholds()
    )
    qdii_redline = cfg.qdii_max_premium_pct if cfg is not None else Decimal("2.50")

    stmt = select(WealthWatchItem).where(WealthWatchItem.family_id == family_id)
    items = list((await session.execute(stmt)).scalars().all())
    if not items:
        return 0

    now_utc = now or datetime.now(UTC)
    now_local = now_utc.astimezone(SHANGHAI)
    day_start_utc = datetime(
        now_local.year, now_local.month, now_local.day, tzinfo=SHANGHAI
    ).astimezone(UTC)

    owns_client = http_client is None
    client = http_client or valuation.create_market_http_client()
    updated = 0
    try:
        yield_10y = await valuation.fetch_china_10y_yield(client)
        for item in items:
            prev_signal = item.signal_level
            snap = await valuation.fetch_etf_quote_and_ma250(
                client, item.code, china_10y_yield=yield_10y
            )
            if snap is not None:
                if snap.latest_price is not None:
                    item.latest_price = snap.latest_price
                if snap.change_pct is not None:
                    item.change_pct = snap.change_pct
                if snap.ma250_deviation_pct is not None:
                    item.ma250_deviation_pct = snap.ma250_deviation_pct
                if snap.qdii_premium_pct is not None:
                    item.qdii_premium_pct = snap.qdii_premium_pct
                if snap.china_10y_yield is not None:
                    item.china_10y_yield = snap.china_10y_yield
                item.data_source = snap.data_source
                item.last_synced_at = now_utc
                updated += 1
            elif yield_10y is not None:
                item.china_10y_yield = yield_10y

            ev = rules.evaluate_watch_signal(item, thresholds, qdii_redline)
            item.signal_level = ev.signal_level
            item.dca_multiplier = ev.dca_multiplier
            item.signal_reason = ev.reason
            if ev.erp_pct is not None:
                item.erp_pct = ev.erp_pct
            session.add(item)

            if emit_alerts and item.bucket != LEGACY_EXIT_BUCKET:
                alert_title: str | None = None
                alert_body: str | None = None
                emoji = "📊"
                if (
                    item.valuation_kind == "qdii_index"
                    and item.qdii_premium_pct is not None
                    and item.qdii_premium_pct > qdii_redline
                ):
                    alert_title = f"「{item.name}」场内溢价偏高预警"
                    alert_body = ev.reason
                    emoji = "⚠️"
                elif ev.signal_level == "deep_green" and prev_signal != "deep_green":
                    alert_title = f"「{item.name}」进入极度低估深绿区"
                    alert_body = ev.reason
                    emoji = "🟢"
                if alert_title and not await _alert_sent_today(
                    session, family_id, alert_title, day_start_utc
                ):
                    await notification_service.notify_family(
                        session,
                        family_id=family_id,
                        notification_type="wealth_signal_alert",
                        title=alert_title,
                        body=alert_body or ev.reason,
                        icon_emoji=emoji,
                        deeplink=_DEEPLINK.format(fid=family_id),
                    )
    finally:
        if owns_client:
            await client.aclose()

    # Also evaluate fundamental-aware take-profit & stop-loss alerts and push critical ones.
    if emit_alerts and cfg is not None:
        h_stmt = select(WealthHolding).where(WealthHolding.family_id == family_id)
        holdings = list((await session.execute(h_stmt)).scalars().all())
        if holdings:
            targets = [BucketTarget.model_validate(b) for b in (cfg.target_allocations or [])]
            b_sigs = rules.aggregate_bucket_signals(items)
            buckets, *_ = rules.compute_bucket_breakdown(
                holdings, targets, cfg.rebalance_drift_pct, b_sigs
            )
            alerts = rules.evaluate_holding_alerts(
                holdings=holdings, watch_items=items, buckets=buckets
            )
            for alert in alerts:
                if alert.kind not in ("take_profit", "valuation_take_profit", "stop_loss"):
                    continue
                if await _alert_sent_today(session, family_id, alert.title, day_start_utc):
                    continue
                icon = "🚨" if alert.kind == "stop_loss" else "🎯"
                await notification_service.notify_family(
                    session,
                    family_id=family_id,
                    notification_type="wealth_signal_alert",
                    title=alert.title,
                    body=alert.suggested_action,
                    icon_emoji=icon,
                    deeplink=_DEEPLINK.format(fid=family_id),
                )

    return updated


async def check_wealth_sync(session: AsyncSession, *, now: datetime | None = None) -> int:
    """One pass over all families with the wealth plugin enabled."""
    now_local = (now or datetime.now(SHANGHAI)).astimezone(SHANGHAI)
    # Only run scheduled refreshes on weekdays after market open (09:30~21:00).
    if now_local.weekday() >= 5 or now_local.hour < 9 or now_local.hour > 21:
        return 0

    total = 0
    async with valuation.create_market_http_client() as client:
        for family_id in await _families_with_wealth(session):
            total += await sync_family_watchlist(
                session,
                family_id,
                http_client=client,
                emit_alerts=True,
                now=now_local.astimezone(UTC),
            )
    await session.commit()
    return total


async def run_wealth_sync_loop(stop: asyncio.Event) -> None:
    """Poll loop: sync market quotes & signals, then idle until next tick."""
    logger.info("wealth sync loop started")
    while not stop.is_set():
        try:
            async with async_session_maker() as session:
                count = await check_wealth_sync(session)
                if count:
                    logger.info("wealth sync: refreshed %d watch item(s)", count)
        except Exception:  # noqa: BLE001 — the loop must survive transient failures
            logger.exception("wealth sync failed")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=settings.wealth_sync_poll_seconds)
    logger.info("wealth sync loop stopped")
