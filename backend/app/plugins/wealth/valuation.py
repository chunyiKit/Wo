"""China-mainland-accessible ETF quote, QDII premium, 250D MA, and China 10Y yield fetcher.

Uses only `httpx` (already in wo-backend, zero extra dependencies):
- Tencent Finance (`qt.gtimg.cn`): real-time ETF price, daily change %, and exact
  IOPV-based premium/discount rate (`parts[77]`), ultra-reliable from mainland CVM.
- Tencent Finance (`web.ifzq.gtimg.cn`): 250 forward-adjusted daily closes (`qfqday`)
  for computing 250-day MA deviation (`ma250_deviation_pct`).
- EastMoney Datacenter (`RPTA_WEB_TREASURYYIELD`): latest China 10Y treasury bond yield
  (`EMM00166466`) for ERP equity-bond risk premium calculation.

Every network failure degrades gracefully — previous metrics are preserved.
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
    "Connection": "close",
}


@dataclass(frozen=True)
class MarketQuoteSnapshot:
    latest_price: Decimal | None = None
    change_pct: Decimal | None = None
    qdii_premium_pct: Decimal | None = None
    ma250_deviation_pct: Decimal | None = None
    china_10y_yield: Decimal | None = None
    data_source: str = "gtimg"


def tencent_symbol(code: str) -> str | None:
    """Convert a 6-digit China A-share / ETF code into Tencent symbol (`sh510300` / `sz159201`)."""
    cleaned = code.strip()
    if len(cleaned) != 6 or not cleaned.isdigit():
        return None
    if cleaned[0] in ("5", "6", "9"):
        return f"sh{cleaned}"
    return f"sz{cleaned}"


def eastmoney_secid(code: str) -> str | None:
    """Convert a 6-digit code into EastMoney `market.code` secid."""
    cleaned = code.strip()
    if len(cleaned) != 6 or not cleaned.isdigit():
        return None
    if cleaned[0] in ("5", "6", "9"):
        return f"1.{cleaned}"
    return f"0.{cleaned}"


def _to_decimal(val: Any, *, scale: Decimal = _FOUR) -> Decimal | None:
    if val is None or val == "" or val == "-" or isinstance(val, bool):
        return None
    try:
        return Decimal(str(val).strip()).quantize(scale, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        return None


async def fetch_china_10y_yield(client: httpx.AsyncClient) -> Decimal | None:
    """Fetch latest China 10-year treasury bond yield (%) from EastMoney datacenter."""
    url = "https://datacenter-web.eastmoney.com/api/data/v1/get"
    params = {
        "reportName": "RPTA_WEB_TREASURYYIELD",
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
    """Fetch ETF price, daily change %, IOPV premium/discount %, and 250D MA deviation."""
    symbol = tencent_symbol(code)
    if symbol is None:
        return None

    latest_price: Decimal | None = None
    change_pct: Decimal | None = None
    qdii_premium_pct: Decimal | None = None
    ma250_deviation_pct: Decimal | None = None

    # 1. Tencent Finance real-time quote (parts: [3]=price, [4]=prev_close, [32]=change%, [77]=premium%).
    try:
        q_resp = await client.get(f"https://qt.gtimg.cn/q={symbol}", headers=_HEADERS)
        q_resp.raise_for_status()
        text = q_resp.text.strip()
        if "~" in text:
            parts = text.split("~")
            if len(parts) > 33:
                latest_price = _to_decimal(parts[3], scale=_FOUR)
                if latest_price is None or latest_price <= Decimal("0"):
                    latest_price = _to_decimal(parts[4], scale=_FOUR)
                change_pct = _to_decimal(parts[32], scale=_CENT)
            if len(parts) > 77:
                prem = _to_decimal(parts[77], scale=_CENT)
                # Guard against bogus outliers while preserving real QDII premiums (e.g. +15%).
                if prem is not None and Decimal("-50") < prem < Decimal("80"):
                    qdii_premium_pct = prem
    except Exception:  # noqa: BLE001 — degrade gracefully
        logger.debug("wealth: failed to fetch gtimg quote for %s", code, exc_info=True)

    # 2. Tencent Finance 250-day forward-adjusted K-line for MA250 deviation.
    try:
        k_resp = await client.get(
            "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
            params={"param": f"{symbol},day,,,250,qfq"},
            headers=_HEADERS,
        )
        k_resp.raise_for_status()
        sym_data = (k_resp.json().get("data") or {}).get(symbol) or {}
        klines = sym_data.get("qfqday") or sym_data.get("day") or []
        closes: list[Decimal] = []
        for row in klines:
            if isinstance(row, list) and len(row) >= 3:
                c = _to_decimal(row[2], scale=_FOUR)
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
        logger.debug("wealth: failed to fetch gtimg kline for %s", code, exc_info=True)

    if latest_price is None and ma250_deviation_pct is None and qdii_premium_pct is None:
        return None

    return MarketQuoteSnapshot(
        latest_price=latest_price,
        change_pct=change_pct,
        qdii_premium_pct=qdii_premium_pct,
        ma250_deviation_pct=ma250_deviation_pct,
        china_10y_yield=china_10y_yield,
        data_source="gtimg",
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
    "tencent_symbol",
]
