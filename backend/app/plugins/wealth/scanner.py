"""Holding screenshot batch scanner — turn brokerage / Alipay holding screenshots into drafts.

Mirrors `app.plugins.accounting.receipt`:
- Calls `ai_complete_vision(..., ai_type="multimodal")` with inlined image bytes.
- Never persists the images and never mutates the DB directly — returns drafts
  matched against existing family holdings so the user reviews & batch-applies.
- Accepts 1..6 screenshots at once and deduplicates overlapping scroll rows
  (e.g., two consecutive Alipay fund list screenshots sharing 1-2 middle items).
"""

from __future__ import annotations

import json
import logging
import re
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any
from uuid import UUID

from app.plugins.wealth.models import (
    CHANNEL_KINDS,
    LEGACY_EXIT_BUCKET,
    SHARE_CLASS_KINDS,
    HoldingScanDraft,
    HoldingScanResult,
    WealthHolding,
)
from app.services.ai import AiError, ai_complete_vision

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

_MAX_TOKENS = 2600
_CENT = Decimal("0.01")
_FOUR = Decimal("0.0001")

_SYSTEM_PROMPT = (
    "你是中国家庭理财持仓截图识别助手。用户会发来券商（如华泰/东方财富/招商/同花顺）场内 ETF 持仓截图，"
    "或支付宝/天天基金等场外基金持仓截图。请准确提取图中全部持仓条目。"
    "只输出一个 JSON 对象，不要任何额外文字、解释或代码块标记。"
)

_USER_PROMPT = (
    "请识别这张持仓截图中的所有基金 / ETF / 股票持仓，返回如下 JSON 对象：\n"
    "{\n"
    '  "channel": "broker 或 alipay 或 bank 或 other（券商普通交易/证券持仓填 broker，支付宝基金填 alipay）",\n'
    '  "items": [\n'
    "    {\n"
    '      "name": "标的名称（完整中文名）",\n'
    '      "code": "6位基金/ETF/股票代码（截图里没有则填 null）",\n'
    '      "market_value": 15092.00,\n'
    '      "holding_pnl": -1915.00,\n'
    '      "shares": 2000,\n'
    '      "unit_cost": 8.504,\n'
    '      "current_price": 7.546,\n'
    '      "auto_dca_active": false\n'
    "    }\n"
    "  ]\n"
    "}\n"
    "注意：\n"
    "1. market_value 是当前持有金额/市值（正数，人民币元）；holding_pnl 是累计持有盈亏（盈利为正数、亏损为负数，不要误填成昨日收益）；\n"
    "2. 支付宝截图中「持有收益/率」那一列才是 holding_pnl，不要把金额下方小字「昨日收益」当成 holding_pnl；\n"
    "3. 如果支付宝条目上明显标注有「定投」标签，auto_dca_active 填 true，否则填 false；\n"
    "4. 截断或被遮挡看不清金额的条目请忽略，不要猜测数字；看不到的字段（如 shares/unit_cost/current_price/code）填 null。"
)


def _strip_fence(text: str) -> str:
    s = text.strip()
    if s.startswith("```"):
        s = s.split("\n", 1)[1] if "\n" in s else s
        s = s.rsplit("```", 1)[0]
    return s.strip()


def _parse_decimal(
    value: Any,
    *,
    allow_negative: bool = False,
    scale: Decimal = _CENT,
) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    cleaned = str(value).strip().replace(",", "").replace("，", "").lstrip("¥￥$+")
    if not cleaned:
        return None
    try:
        num = Decimal(cleaned)
    except (InvalidOperation, ValueError):
        return None
    if not allow_negative and num < Decimal("0"):
        return None
    return num.quantize(scale)


def _normalize_code(value: Any) -> str | None:
    if not isinstance(value, str | int):
        return None
    cleaned = re.sub(r"\s+", "", str(value))
    if not cleaned:
        return None
    # Keep 5-6 digit stock/ETF/fund codes or clean ticker symbols.
    return cleaned[:20]


def _normalize_name_key(name: str) -> str:
    """Normalize a fund/ETF name for fuzzy dedup and matching across truncated rows."""
    s = name.strip().lower()
    s = re.sub(r"[.…\s\-_()（）【】\[\]]+", "", s)
    return s


def _names_match(a: str, b: str) -> bool:
    ka, kb = _normalize_name_key(a), _normalize_name_key(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    # Handle Alipay truncated names like "天弘中证工业有色金属主题ETF..."
    short, long = (ka, kb) if len(ka) <= len(kb) else (kb, ka)
    return len(short) >= 8 and long.startswith(short)


def infer_share_class(name: str, code: str | None, channel: str) -> str:
    """Infer ETF / Class A / Class C / Bond / Cash / Stock from name and channel."""
    upper = name.upper()
    if "联接" in name or channel == "alipay":
        if upper.endswith("C") or "(QDII)C" in upper or "联接C" in upper:
            return "class_c"
        if upper.endswith("A") or "(QDII)A" in upper or "联接A" in upper:
            return "class_a"
        if "债" in name:
            return "bond"
        if "货币" in name or "余额宝" in name:
            return "cash"
        return "class_a"
    if "债" in name or "存单" in name or "理财" in name:
        return "bond"
    if "ETF" in upper or (code and len(code) == 6 and code.startswith(("51", "56", "58", "15"))):
        return "etf"
    if channel == "bank":
        return "bond"
    return "stock"


def infer_bucket(name: str, share_class: str, allowed_core_buckets: set[str]) -> str:
    """Suggest the best asset bucket for a newly scanned holding."""
    lower = name.lower()
    if any(k in lower for k in ("黄金", "au9999")):
        return "gold" if "gold" in allowed_core_buckets else LEGACY_EXIT_BUCKET
    if any(k in lower for k in ("红利", "现金流", "低波")):
        return "dividend_fcf" if "dividend_fcf" in allowed_core_buckets else LEGACY_EXIT_BUCKET
    if any(k in lower for k in ("沪深300", "中证a500", "a500", "中证500", "上证50")):
        return "cn_broad" if "cn_broad" in allowed_core_buckets else LEGACY_EXIT_BUCKET
    if any(k in lower for k in ("标普", "纳指", "纳斯达克", "道琼斯", "日经")):
        return "overseas_broad" if "overseas_broad" in allowed_core_buckets else LEGACY_EXIT_BUCKET
    if share_class in ("bond", "cash") or any(k in lower for k in ("国债", "短债", "纯债", "存单")):
        return "fixed_income" if "fixed_income" in allowed_core_buckets else LEGACY_EXIT_BUCKET
    # Legacy sector / high-volatility theme ETFs default into the orderly exit zone.
    if any(
        k in lower
        for k in ("电力", "公用事业", "有色", "军工", "恒生科技", "创业板", "半导体", "医药", "白酒", "新能源")
    ):
        return LEGACY_EXIT_BUCKET
    return "cn_broad" if "cn_broad" in allowed_core_buckets else LEGACY_EXIT_BUCKET


def _find_existing_match(
    draft_name: str,
    draft_code: str | None,
    draft_channel: str,
    existing: list[WealthHolding],
) -> WealthHolding | None:
    if draft_code:
        # Exact channel + code first, then code alone.
        for h in existing:
            if h.code and h.code.upper() == draft_code.upper() and h.channel == draft_channel:
                return h
        for h in existing:
            if h.code and h.code.upper() == draft_code.upper():
                return h
    for h in existing:
        if h.channel == draft_channel and _names_match(h.name, draft_name):
            return h
    for h in existing:
        if _names_match(h.name, draft_name):
            return h
    return None


def parse_holdings_json(
    raw: str,
    *,
    existing_holdings: list[WealthHolding] | None = None,
    allowed_core_buckets: set[str] | None = None,
) -> list[HoldingScanDraft]:
    """Parse one vision response into validated HoldingScanDraft rows (pure function)."""
    try:
        data = json.loads(_strip_fence(raw))
    except (json.JSONDecodeError, ValueError) as exc:
        raise AiError("没认出持仓截图内容，请确认截图清晰包含金额") from exc
    if not isinstance(data, dict):
        raise AiError("AI 返回格式不是 JSON 对象")

    raw_channel = str(data.get("channel") or "broker").strip().lower()
    default_channel = raw_channel if raw_channel in CHANNEL_KINDS else "broker"
    raw_items = data.get("items")
    if not isinstance(raw_items, list):
        raise AiError("AI 返回中缺少 items 列表")

    core_set = allowed_core_buckets or {
        "fixed_income",
        "cn_broad",
        "dividend_fcf",
        "overseas_broad",
        "gold",
    }
    existing = existing_holdings or []
    drafts: list[HoldingScanDraft] = []

    for entry in raw_items:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "").strip()[:60]
        if not name:
            continue
        mv = _parse_decimal(entry.get("market_value"), allow_negative=False, scale=_CENT)
        if mv is None or mv <= Decimal("0"):
            continue
        pnl = _parse_decimal(entry.get("holding_pnl"), allow_negative=True, scale=_CENT)
        if pnl is None:
            pnl = Decimal("0.00")
        cost = max(Decimal("0.00"), (mv - pnl).quantize(_CENT))

        item_channel = str(entry.get("channel") or default_channel).strip().lower()
        channel = item_channel if item_channel in CHANNEL_KINDS else default_channel
        code = _normalize_code(entry.get("code"))
        raw_sc = str(entry.get("share_class") or "").strip().lower()
        share_class = (
            raw_sc if raw_sc in SHARE_CLASS_KINDS else infer_share_class(name, code, channel)
        )

        shares = _parse_decimal(entry.get("shares"), allow_negative=False, scale=_FOUR)
        unit_cost = _parse_decimal(entry.get("unit_cost"), allow_negative=False, scale=_FOUR)
        current_price = _parse_decimal(
            entry.get("current_price"), allow_negative=False, scale=_FOUR
        )
        auto_dca = bool(entry.get("auto_dca_active", False))

        matched = _find_existing_match(name, code, channel, existing)
        bucket = matched.bucket if matched else infer_bucket(name, share_class, core_set)
        owner_label = matched.owner_label if matched else None

        drafts.append(
            HoldingScanDraft(
                name=matched.name if matched and "..." in name else name,
                code=code or (matched.code if matched else None),
                channel=channel,  # type: ignore[arg-type]
                share_class=matched.share_class if matched else share_class,  # type: ignore[arg-type]
                bucket=bucket,
                owner_label=owner_label,
                market_value=mv,
                cost_basis=cost,
                holding_pnl=pnl,
                shares=shares,
                unit_cost=unit_cost,
                current_price=current_price,
                auto_dca_active=auto_dca,
                matched_holding_id=matched.id if matched else None,
                matched_holding_name=matched.name if matched else None,
                previous_market_value=matched.market_value if matched else None,
            )
        )

    return drafts


def merge_and_dedupe_drafts(batches: list[list[HoldingScanDraft]]) -> list[HoldingScanDraft]:
    """Deduplicate overlapping items across multiple consecutive screenshots."""
    merged: list[HoldingScanDraft] = []
    for batch in batches:
        for item in batch:
            dup_idx: int | None = None
            for idx, existing in enumerate(merged):
                same_code = (
                    item.code
                    and existing.code
                    and item.code.upper() == existing.code.upper()
                    and item.channel == existing.channel
                )
                same_name = item.channel == existing.channel and _names_match(
                    existing.name, item.name
                )
                if same_code or same_name:
                    dup_idx = idx
                    break
            if dup_idx is None:
                merged.append(item)
            else:
                # Prefer the entry with richer details (longer non-truncated name or code).
                prev = merged[dup_idx]
                prev_score = (1 if prev.code else 0) + (0 if "..." in prev.name else 1) + len(prev.name)
                new_score = (1 if item.code else 0) + (0 if "..." in item.name else 1) + len(item.name)
                if new_score > prev_score:
                    merged[dup_idx] = item
    return merged


async def scan_holding_screenshots(
    session: AsyncSession,
    family_id: UUID,
    images: list[tuple[bytes, str]],
    *,
    existing_holdings: list[WealthHolding],
    allowed_core_buckets: set[str],
) -> HoldingScanResult:
    """Run vision recognition across 1..6 holding screenshots and return deduplicated drafts."""
    batches: list[list[HoldingScanDraft]] = []
    warnings: list[str] = []

    for idx, (image_bytes, content_type) in enumerate(images, start=1):
        try:
            res = await ai_complete_vision(
                session=session,
                family_id=family_id,
                ai_type="multimodal",
                system=_SYSTEM_PROMPT,
                user=_USER_PROMPT,
                image_data=image_bytes,
                content_type=content_type,
                max_tokens=_MAX_TOKENS,
            )
            batch = parse_holdings_json(
                res.content,
                existing_holdings=existing_holdings,
                allowed_core_buckets=allowed_core_buckets,
            )
            if not batch:
                warnings.append(f"第 {idx} 张截图未识别到有效持仓条目")
            else:
                batches.append(batch)
        except AiError as exc:
            if len(images) == 1:
                raise
            warnings.append(f"第 {idx} 张截图识别失败：{exc}")

    merged = merge_and_dedupe_drafts(batches)
    if not merged and warnings:
        raise AiError("；".join(warnings))
    return HoldingScanResult(items=merged, warnings=warnings)


__all__ = [
    "infer_bucket",
    "infer_share_class",
    "merge_and_dedupe_drafts",
    "parse_holdings_json",
    "scan_holding_screenshots",
]
