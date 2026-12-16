"""China-mainland-accessible ETF quote, QDII premium, and 250D MA valuation fetcher.

Uses only `httpx` (already installed in wo-backend, zero extra dependencies) to
query public EastMoney quote/kline/treasury endpoints reachable directly from
mainland China CVM instances. Every network error degrades gracefully — previous
valuation metrics are preserved instead of crashing the sync loop.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

_CENT = Decimal("0.01")
_FOUR = Decimal("0.0001")
_HUNDRED = Decimal("100")

# Seed watchlist inserted on a family's first access to the wealth plugin.
DEFAULT_WATCHLIST: tuple[dict[str, Any], ...] = (
    {
        "code": "510300",
        "name": "沪深300ETF",
        "bucket": "cn_broad",
        "valuation_kind": "cn_index",
        "index_code": "000300",
    },
    {
        "code": "512050",
        "name": "中证A500ETF",
        "bucket": "cn_broad",
        "valuation_kind": "cn_index",
        "index_code": "000510",
    },
    {
        "code": "563020",
        "name": "红利低波ETF",
        "bucket": "dividend_fcf",
        "valuation_kind": "dividend_index",
        "index_code": "H30269",
    },
    {
        "code": "159201",
        "name": "自由现金流ETF",
        "bucket": "dividend_fcf",
        "valuation_kind": "dividend_index",
        "index_code": "980092",
    },
    {
        "code": "513500",
        "name": "标普500ETF",
        "bucket": "overseas_broad",
        "valuation_kind": "qdii_index",
        "index_code": "SPX",
    },
    {
        "code": "513100",
        "name": "纳指ETF",
        "bucket": "overseas_broad",
        "valuation_kind": "qdii_index",
        "index_code": "NDX",
    },
    {
        "code": "518880",
        "name": "黄金ETF",
        "bucket": "gold",
        "valuation_kind": "gold",
        "index_code": "AU9999",
    },
    {
        "code": "513010",
        "name": "恒生科技ETF",
        "bucket": "legacy_exit",
        "valuation_kind": "qdii_index",
        "index_code": "HSTECH",
    },
)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Referer": "https://quote.eastmoney.com/",
}


@dataclass(frozen=True)
class MarketQuoteSnapshot:
    latest_price: Decimal | None = None
    change_pct: Decimal | None = None
    qdii_premium_pct: Decimal | None = None
    ma250_deviation_pct: Decimal | None = None
    china_10y_yield: Decimal | None = None
    data_source: str = "eastmoney"


def eastmoney_secid(code: str) -> str | None:
    """Convert a 6-digit China A-share / ETF code into EastMoney `market.code` secid.

    Shanghai (market=1): codes starting with 5, 6, 9 (e.g. 510300, 518880, 563020).
    Shenzhen (market=0): codes starting with 0, 1, 2, 3 (e.g. 159201, 159399).
    """
    cleaned = code.strip()
    if len(cleaned) != 6 or not cleaned.isdigit():
        return None
    if cleaned[0] in ("5", "6", "9"):
        return f"1.{cleaned}"
    return f"0.{cleaned}"


def _to_decimal(val: Any, *, scale: Decimal = _FOUR) -> Decimal | None:
    if val is None or val == "-" or isinstance(val, bool):
        return None
    try:
        return Decimal(str(val)).quantize(scale, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        return None


def _parse_eastmoney_scaled(raw: Any, divisor: int, *, scale: Decimal) -> Decimal | None:
    """EastMoney quote fields return integers scaled by 100 or 1000 (or '-')."""
    d = _to_decimal(raw, scale=Decimal("0.000001"))
    if d is None:
        return None
    return (d / Decimal(divisor)).quantize(scale, rounding=ROUND_HALF_UP)


async def fetch_china_10y_yield(client: httpx.AsyncClient) -> Decimal | None:
    """Fetch latest China 10-year treasury bond yield (%) from EastMoney datacenter."""
    url = "https://datacenter-web.eastmoney.com/api/data/v1/get"
    params = {
        "reportName": "RPT_BOND_CB_ANALYSIS",
        "columns": "SOLAR_DATE,EMM00166466",
        "pageSize": "1",
        "sortColumns": "SOLAR_DATE",
        "sortTypes": "-1",
    }
    try:
        resp = await client.get(url, params=params, headers=_HEADERS)
        resp.raise_for_status()
        rows = (resp.json().get("result") or {}).get("data") or []
        if rows:
            val = _to_decimal(rows[0].get("EMM00166466"), scale=Decimal("0.001"))
            if val is not None and Decimal("0.5") <= val <= Decimal("10"):
                return val
    except Exception:  # noqa: BLE001 — degrade gracefully
        logger.debug("wealth: failed to fetch china 10y treasury yield", exc_info=True)
    return None


async def fetch_etf_quote_and_ma250(
    client: httpx.AsyncClient,
    code: str,
    *,
    china_10y_yield: Decimal | None = None,
) -> MarketQuoteSnapshot | None:
    """Fetch ETF price, daily change %, IOPV-based QDII premium %, and 250D MA deviation."""
    secid = eastmoney_secid(code)
    if secid is None:
        return None

    latest_price: Decimal | None = None
    change_pct: Decimal | None = None
    qdii_premium_pct: Decimal | None = None
    ma250_deviation_pct: Decimal | None = None

    # 1. Real-time / latest close quote + IOPV (f43=price*1000, f170=change%*100, f441=IOPV*1000).
    try:
        q_resp = await client.get(
            "https://push2.eastmoney.com/api/qt/stock/get",
            params={
                "secid": secid,
                "fields": "f43,f57,f58,f60,f170,f441,f59",
            },
            headers=_HEADERS,
        )
        q_resp.raise_for_status()
        data = q_resp.json().get("data") or {}
        if isinstance(data, dict) and data:
            # f59 = decimal precision of the instrument (3 for ETFs, 2 for equities).
            decimals = int(data.get("f59") or 3)
            price_div = 10**decimals
            latest_price = _parse_eastmoney_scaled(data.get("f43"), price_div, scale=_FOUR)
            if latest_price is None or latest_price <= Decimal("0"):
                latest_price = _parse_eastmoney_scaled(data.get("f60"), price_div, scale=_FOUR)
            change_pct = _parse_eastmoney_scaled(data.get("f170"), 100, scale=_CENT)
            iopv = _parse_eastmoney_scaled(data.get("f441"), price_div, scale=_FOUR)
            if (
                latest_price is not None
                and latest_price > Decimal("0")
                and iopv is not None
                and iopv > Decimal("0")
            ):
                qdii_premium_pct = ((latest_price - iopv) / iopv * _HUNDRED).quantize(
                    _CENT, rounding=ROUND_HALF_UP
                )
    except Exception:  # noqa: BLE001 — degrade gracefully
        logger.debug("wealth: failed to fetch quote for %s", code, exc_info=True)

    # 2. Recent 250 daily closes (forward-adjusted fqt=1) to compute MA250 deviation.
    try:
        k_resp = await client.get(
            "https://push2his.eastmoney.com/api/qt/stock/kline/get",
            params={
                "secid": secid,
                "fields1": "f1,f2,f3,f4,f5,f6",
                "fields2": "f51,f53",
                "klt": "101",
                "fqt": "1",
                "end": "20500101",
                "lmt": "250",
            },
            headers=_HEADERS,
        )
        k_resp.raise_for_status()
        klines = (k_resp.json().get("data") or {}).get("klines") or []
        closes: list[Decimal] = []
        for row in klines:
            parts = str(row).split(",")
            if len(parts) >= 2:
                c = _to_decimal(parts[1], scale=_FOUR)
                if c is not None and c > Decimal("0"):
                    closes.append(c)
        if len(closes) >= 60:
            ma = sum(closes, Decimal("0")) / Decimal(len(closes))
            ref_price = latest_price or closes[-1]
            if ma > Decimal("0"):
                ma250_deviation_pct = ((ref_price - ma) / ma * _HUNDRED).quantize(
                    _CENT, rounding=ROUND_HALF_UP
                )
            if latest_price is None:
                latest_price = closes[-1]
    except Exception:  # noqa: BLE001 — degrade gracefully
        logger.debug("wealth: failed to fetch kline for %s", code, exc_info=True)

    if latest_price is None and ma250_deviation_pct is None and qdii_premium_pct is None:
        return None

    return MarketQuoteSnapshot(
        latest_price=latest_price,
        change_pct=change_pct,
        qdii_premium_pct=qdii_premium_pct,
        ma250_deviation_pct=ma250_deviation_pct,
        china_10y_yield=china_10y_yield,
        data_source="eastmoney",
    )


def create_market_http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(settings.wealth_market_timeout_seconds),
        follow_redirects=True,
    )


__all__ = [
    "DEFAULT_WATCHLIST",
    "MarketQuoteSnapshot",
    "create_market_http_client",
    "eastmoney_secid",
    "fetch_china_10y_yield",
    "fetch_etf_quote_and_ma250",
]
