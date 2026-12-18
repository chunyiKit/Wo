"""Family wealth (家庭理财) routes.

URL space: `/families/{family_id}/plugins/wealth/...`
- Member routes enforce `require_membership`.
- External Mac Antigravity agent routes (`/agent/...`) enforce the shared
  `X-Wealth-Agent-Token` header (mirroring `POST /app/release`), so the Mac
  agent can pull sanitized snapshots and push Gemini 4 Neon briefings to a
  mainland China backend with zero API cost and no server-side proxy.
"""

from __future__ import annotations

import hmac
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Header, UploadFile
from sqlmodel import select

from app.api.deps import SessionDep
from app.core.auth import CurrentUserDep
from app.core.config import settings
from app.core.errors import AppError, ErrorCode
from app.core.images import validate_image
from app.core.permissions import require_membership
from app.core.response import ApiResponse, ok
from app.models.family import Family
from app.plugins.wealth import reminders, rules, scanner, service
from app.plugins.wealth.models import (
    AgentFundamentalsRequest,
    AgentHoldingFixRequest,
    AgentTradeRequest,
    AgentTradeResponse,
    AgentWatchMetricsRequest,
    HoldingBatchUpsertRequest,
    HoldingBatchUpsertResponse,
    HoldingScanResult,
    ValuationThresholds,
    WealthAgentSnapshot,
    WealthBriefing,
    WealthBriefingCreate,
    WealthBriefingRead,
    WealthConfigRead,
    WealthConfigUpdate,
    WealthDashboardRead,
    WealthDecision,
    WealthDecisionCreate,
    WealthDecisionRead,
    WealthHolding,
    WealthHoldingCreate,
    WealthHoldingRead,
    WealthHoldingUpdate,
    WealthWatchCreate,
    WealthWatchItem,
    WealthWatchRead,
    WealthWatchUpdate,
)
from app.services.ai import AiError, AiNotConfiguredError
from app.services.membership import member_info_map as member_map

router = APIRouter(
    prefix="/families/{family_id}/plugins/wealth",
    tags=["wealth"],
)

_MAX_SCAN_IMAGES = 6


def _require_agent_token(token: str | None) -> None:
    expected = settings.wealth_agent_token
    if not expected:
        raise AppError(
            ErrorCode.FORBIDDEN,
            "外部理财 Agent 同步未启用（未配置 WEALTH_AGENT_TOKEN）",
            status_code=403,
        )
    if not token or not hmac.compare_digest(token, expected):
        raise AppError(ErrorCode.UNAUTHORIZED, "无效的 Agent 同步 token", status_code=401)


async def _ensure_family_exists(session: SessionDep, family_id: UUID) -> None:
    if await session.get(Family, family_id) is None:
        raise AppError(ErrorCode.NOT_FOUND, "家庭不存在", status_code=404)


def _derive_cost_basis(
    market_value: Decimal,
    holding_pnl: Decimal,
    explicit_cost: Decimal | None,
) -> Decimal:
    if explicit_cost is not None:
        return explicit_cost
    return max(Decimal("0.00"), market_value - holding_pnl)


def _recompute_watch_item(
    item: WealthWatchItem,
    thresholds: ValuationThresholds,
    qdii_redline: Decimal,
) -> None:
    ev = rules.evaluate_watch_signal(item, thresholds, qdii_redline)
    item.signal_level = ev.signal_level
    item.dca_multiplier = ev.dca_multiplier
    item.signal_reason = ev.reason
    if ev.erp_pct is not None:
        item.erp_pct = ev.erp_pct


# ── Dashboard & Config ────────────────────────────────────────────────────────


@router.get("/dashboard", response_model=ApiResponse[WealthDashboardRead])
async def read_dashboard(
    family_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> ApiResponse[WealthDashboardRead]:
    await require_membership(session, current_user.id, family_id)
    dash = await service.compute_dashboard(session, family_id)
    await session.commit()
    return ok(dash)


@router.get("/config", response_model=ApiResponse[WealthConfigRead])
async def read_config(
    family_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> ApiResponse[WealthConfigRead]:
    await require_membership(session, current_user.id, family_id)
    cfg = await service.get_or_init_config(session, family_id)
    await session.commit()
    return ok(service.build_config_read(cfg))


@router.put("/config", response_model=ApiResponse[WealthConfigRead])
async def update_config(
    family_id: UUID,
    payload: WealthConfigUpdate,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> ApiResponse[WealthConfigRead]:
    await require_membership(session, current_user.id, family_id)
    cfg = await service.get_or_init_config(session, family_id)

    if payload.emergency_fund_target is not None:
        cfg.emergency_fund_target = payload.emergency_fund_target
    if payload.living_expense_months is not None:
        cfg.living_expense_months = payload.living_expense_months
    if payload.monthly_invest_ratio is not None:
        cfg.monthly_invest_ratio = payload.monthly_invest_ratio
    if payload.rebalance_drift_pct is not None:
        cfg.rebalance_drift_pct = payload.rebalance_drift_pct
    if payload.qdii_max_premium_pct is not None:
        cfg.qdii_max_premium_pct = payload.qdii_max_premium_pct

    try:
        if payload.target_allocations is not None:
            cfg.target_allocations = rules.validate_target_allocations(payload.target_allocations)
        if payload.valuation_thresholds is not None:
            cfg.valuation_thresholds = rules.validate_valuation_thresholds(
                payload.valuation_thresholds
            )
    except ValueError as exc:
        raise AppError(ErrorCode.VALIDATION_ERROR, str(exc), status_code=422) from exc

    cfg.updated_at = datetime.now(UTC)
    cfg.updated_by = current_user.id
    session.add(cfg)

    # Re-evaluate all watchlist signals immediately if thresholds / redline changed.
    if payload.valuation_thresholds is not None or payload.qdii_max_premium_pct is not None:
        thresholds = ValuationThresholds.model_validate(cfg.valuation_thresholds)
        for w in await service.list_watchlist(session, family_id):
            _recompute_watch_item(w, thresholds, cfg.qdii_max_premium_pct)
            session.add(w)

    await session.commit()
    await session.refresh(cfg)
    return ok(service.build_config_read(cfg))


# ── Holdings CRUD + Screenshot Batch Scan ─────────────────────────────────────


@router.get("/holdings", response_model=ApiResponse[list[WealthHoldingRead]])
async def list_holdings(
    family_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> ApiResponse[list[WealthHoldingRead]]:
    await require_membership(session, current_user.id, family_id)
    rows = await service.list_holdings(session, family_id)
    members = await member_map(session, family_id)
    return ok([service.build_holding_read(r, members) for r in rows])


@router.post("/holdings", response_model=ApiResponse[WealthHoldingRead], status_code=201)
async def create_holding(
    family_id: UUID,
    payload: WealthHoldingCreate,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> ApiResponse[WealthHoldingRead]:
    await require_membership(session, current_user.id, family_id)
    data = payload.model_dump()
    data["name"] = data["name"].strip()
    if data.get("code"):
        data["code"] = data["code"].strip()
    data["cost_basis"] = _derive_cost_basis(
        payload.market_value, payload.holding_pnl, payload.cost_basis
    )
    if payload.fundamental_note or payload.fundamental_status != "healthy":
        data["fundamental_updated_at"] = datetime.now(UTC)
    row = WealthHolding(**data, family_id=family_id, created_by=current_user.id)
    session.add(row)
    await session.commit()
    await session.refresh(row)
    members = await member_map(session, family_id)
    return ok(service.build_holding_read(row, members))


@router.put("/holdings/{holding_id}", response_model=ApiResponse[WealthHoldingRead])
async def update_holding(
    family_id: UUID,
    holding_id: UUID,
    payload: WealthHoldingUpdate,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> ApiResponse[WealthHoldingRead]:
    await require_membership(session, current_user.id, family_id)
    row = await session.get(WealthHolding, holding_id)
    if row is None or row.family_id != family_id:
        raise AppError(ErrorCode.NOT_FOUND, "持仓记录不存在", status_code=404)

    updates = payload.model_dump(exclude_unset=True)
    if "name" in updates and updates["name"] is not None:
        updates["name"] = updates["name"].strip()
    if "code" in updates and updates["code"] is not None:
        updates["code"] = updates["code"].strip() or None
    for key, val in updates.items():
        setattr(row, key, val)

    # Re-derive cost_basis if market_value or holding_pnl changed without explicit cost_basis.
    if "cost_basis" not in updates and (
        "market_value" in updates or "holding_pnl" in updates
    ):
        row.cost_basis = max(Decimal("0.00"), row.market_value - row.holding_pnl)
    if "fundamental_status" in updates or "fundamental_note" in updates:
        row.fundamental_updated_at = datetime.now(UTC)
    row.updated_at = datetime.now(UTC)

    session.add(row)
    await session.commit()
    await session.refresh(row)
    members = await member_map(session, family_id)
    return ok(service.build_holding_read(row, members))


@router.delete("/holdings/{holding_id}", response_model=ApiResponse[dict])
async def delete_holding(
    family_id: UUID,
    holding_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> ApiResponse[dict]:
    await require_membership(session, current_user.id, family_id)
    row = await session.get(WealthHolding, holding_id)
    if row is None or row.family_id != family_id:
        raise AppError(ErrorCode.NOT_FOUND, "持仓记录不存在", status_code=404)
    await session.delete(row)
    await session.commit()
    return ok({"deleted": str(holding_id)})


@router.post("/holdings/scan", response_model=ApiResponse[HoldingScanResult])
async def scan_holdings(
    family_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
    files: Annotated[list[UploadFile], File(...)],
) -> ApiResponse[HoldingScanResult]:
    """Scan 1..6 brokerage/Alipay holding screenshots into reviewable drafts."""
    await require_membership(session, current_user.id, family_id)
    if not files:
        raise AppError(ErrorCode.INVALID_IMAGE, "请至少上传一张持仓截图", status_code=400)
    if len(files) > _MAX_SCAN_IMAGES:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            f"单次最多上传 {_MAX_SCAN_IMAGES} 张截图",
            status_code=400,
        )

    validated_images: list[tuple[bytes, str]] = []
    for f in files:
        content = await f.read(settings.max_upload_bytes + 1)
        if not content:
            raise AppError(ErrorCode.INVALID_IMAGE, "上传的截图为空", status_code=400)
        if len(content) > settings.max_upload_bytes:
            raise AppError(
                ErrorCode.FILE_TOO_LARGE,
                f"截图超过上限 {settings.max_upload_bytes // (1024 * 1024)} MB",
                status_code=413,
            )
        content_type, _ext, _w, _h = validate_image(content)
        validated_images.append((content, content_type))

    cfg = await service.get_or_init_config(session, family_id)
    core_buckets = {str(b.get("code")) for b in (cfg.target_allocations or []) if b.get("code")}
    existing = await service.list_holdings(session, family_id)

    try:
        result = await scanner.scan_holding_screenshots(
            session,
            family_id,
            validated_images,
            existing_holdings=existing,
            allowed_core_buckets=core_buckets,
        )
    except AiNotConfiguredError as exc:
        raise AppError(ErrorCode.INTERNAL, str(exc), status_code=503) from exc
    except AiError as exc:
        raise AppError(ErrorCode.VALIDATION_ERROR, str(exc), status_code=422) from exc

    return ok(result)


@router.post(
    "/holdings/batch-upsert",
    response_model=ApiResponse[HoldingBatchUpsertResponse],
)
async def batch_upsert_holdings(
    family_id: UUID,
    payload: HoldingBatchUpsertRequest,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> ApiResponse[HoldingBatchUpsertResponse]:
    """Apply confirmed scan drafts in one atomic transaction (update matched or insert new)."""
    await require_membership(session, current_user.id, family_id)
    created = 0
    updated = 0
    saved: list[WealthHolding] = []
    now = datetime.now(UTC)

    for item in payload.items:
        target: WealthHolding | None = None
        if item.matched_holding_id is not None:
            cand = await session.get(WealthHolding, item.matched_holding_id)
            if cand is not None and cand.family_id == family_id:
                target = cand

        cost = _derive_cost_basis(item.market_value, item.holding_pnl, item.cost_basis)
        if target is not None:
            target.name = item.name.strip()
            target.code = item.code.strip() if item.code else target.code
            target.channel = item.channel
            target.share_class = item.share_class
            target.bucket = item.bucket
            if item.owner_label is not None:
                target.owner_label = item.owner_label
            target.market_value = item.market_value
            target.cost_basis = cost
            target.holding_pnl = item.holding_pnl
            if item.shares is not None:
                target.shares = item.shares
            if item.unit_cost is not None:
                target.unit_cost = item.unit_cost
            if item.current_price is not None:
                target.current_price = item.current_price
            if item.exit_target_note is not None:
                target.exit_target_note = item.exit_target_note
            target.auto_dca_active = item.auto_dca_active
            target.updated_at = now
            session.add(target)
            saved.append(target)
            updated += 1
        else:
            row = WealthHolding(
                family_id=family_id,
                name=item.name.strip(),
                code=item.code.strip() if item.code else None,
                channel=item.channel,
                share_class=item.share_class,
                bucket=item.bucket,
                owner_label=item.owner_label,
                market_value=item.market_value,
                cost_basis=cost,
                holding_pnl=item.holding_pnl,
                shares=item.shares,
                unit_cost=item.unit_cost,
                current_price=item.current_price,
                exit_target_note=item.exit_target_note,
                auto_dca_active=item.auto_dca_active,
                created_by=current_user.id,
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            saved.append(row)
            created += 1

    await session.commit()
    for row in saved:
        await session.refresh(row)
    members = await member_map(session, family_id)
    return ok(
        HoldingBatchUpsertResponse(
            created=created,
            updated=updated,
            holdings=[service.build_holding_read(r, members) for r in saved],
        )
    )


# ── Watchlist / Valuation Signals ─────────────────────────────────────────────


@router.get("/watchlist", response_model=ApiResponse[list[WealthWatchRead]])
async def list_watchlist(
    family_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> ApiResponse[list[WealthWatchRead]]:
    await require_membership(session, current_user.id, family_id)
    rows = await service.list_watchlist(session, family_id)
    await session.commit()
    return ok([service.build_watch_read(r) for r in rows])


@router.post("/watchlist", response_model=ApiResponse[WealthWatchRead], status_code=201)
async def create_watch_item(
    family_id: UUID,
    payload: WealthWatchCreate,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> ApiResponse[WealthWatchRead]:
    await require_membership(session, current_user.id, family_id)
    cfg = await service.get_or_init_config(session, family_id)
    thresholds = ValuationThresholds.model_validate(cfg.valuation_thresholds)
    row = WealthWatchItem(
        family_id=family_id,
        code=payload.code.strip(),
        name=payload.name.strip(),
        bucket=payload.bucket,
        valuation_kind=payload.valuation_kind,
        index_code=payload.index_code.strip() if payload.index_code else None,
        pe=payload.pe,
        pe_percentile_10y=payload.pe_percentile_10y,
        pb=payload.pb,
        pb_percentile_10y=payload.pb_percentile_10y,
        dividend_yield=payload.dividend_yield,
        china_10y_yield=payload.china_10y_yield,
        erp_percentile_10y=payload.erp_percentile_10y,
        ma250_deviation_pct=payload.ma250_deviation_pct,
        qdii_premium_pct=payload.qdii_premium_pct,
        data_source="manual" if payload.pe_percentile_10y is not None else None,
    )
    _recompute_watch_item(row, thresholds, cfg.qdii_max_premium_pct)
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return ok(service.build_watch_read(row))


@router.put("/watchlist/{item_id}", response_model=ApiResponse[WealthWatchRead])
async def update_watch_item(
    family_id: UUID,
    item_id: UUID,
    payload: WealthWatchUpdate,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> ApiResponse[WealthWatchRead]:
    await require_membership(session, current_user.id, family_id)
    row = await session.get(WealthWatchItem, item_id)
    if row is None or row.family_id != family_id:
        raise AppError(ErrorCode.NOT_FOUND, "观察标的不存在", status_code=404)

    cfg = await service.get_or_init_config(session, family_id)
    thresholds = ValuationThresholds.model_validate(cfg.valuation_thresholds)
    for key, val in payload.model_dump(exclude_unset=True).items():
        setattr(row, key, val)
    _recompute_watch_item(row, thresholds, cfg.qdii_max_premium_pct)
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return ok(service.build_watch_read(row))


@router.delete("/watchlist/{item_id}", response_model=ApiResponse[dict])
async def delete_watch_item(
    family_id: UUID,
    item_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> ApiResponse[dict]:
    await require_membership(session, current_user.id, family_id)
    row = await session.get(WealthWatchItem, item_id)
    if row is None or row.family_id != family_id:
        raise AppError(ErrorCode.NOT_FOUND, "观察标的不存在", status_code=404)
    await session.delete(row)
    await session.commit()
    return ok({"deleted": str(item_id)})


@router.post("/watchlist/refresh", response_model=ApiResponse[list[WealthWatchRead]])
async def refresh_watchlist(
    family_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> ApiResponse[list[WealthWatchRead]]:
    await require_membership(session, current_user.id, family_id)
    await service.get_or_init_config(session, family_id)
    await reminders.sync_family_watchlist(session, family_id, emit_alerts=False)
    await session.commit()
    rows = await service.list_watchlist(session, family_id)
    return ok([service.build_watch_read(r) for r in rows])


# ── AI Briefings & Decision Log ───────────────────────────────────────────────


@router.get("/briefings", response_model=ApiResponse[list[WealthBriefingRead]])
async def list_briefings(
    family_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
    limit: int = 30,
) -> ApiResponse[list[WealthBriefingRead]]:
    await require_membership(session, current_user.id, family_id)
    rows = await service.list_briefings(session, family_id, limit=min(max(limit, 1), 100))
    members = await member_map(session, family_id)
    return ok([service.build_briefing_read(r, members) for r in rows])


@router.get("/briefings/{briefing_id}", response_model=ApiResponse[WealthBriefingRead])
async def get_briefing(
    family_id: UUID,
    briefing_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> ApiResponse[WealthBriefingRead]:
    await require_membership(session, current_user.id, family_id)
    row = await session.get(WealthBriefing, briefing_id)
    if row is None or row.family_id != family_id:
        raise AppError(ErrorCode.NOT_FOUND, "研报不存在", status_code=404)
    members = await member_map(session, family_id)
    return ok(service.build_briefing_read(row, members))


@router.post("/briefings", response_model=ApiResponse[WealthBriefingRead], status_code=201)
async def create_briefing(
    family_id: UUID,
    payload: WealthBriefingCreate,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> ApiResponse[WealthBriefingRead]:
    await require_membership(session, current_user.id, family_id)
    row = await service.publish_briefing(
        session, family_id, payload, created_by=current_user.id
    )
    await session.commit()
    await session.refresh(row)
    members = await member_map(session, family_id)
    return ok(service.build_briefing_read(row, members))


@router.post("/briefings/generate", response_model=ApiResponse[WealthBriefingRead], status_code=201)
async def generate_briefing(
    family_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> ApiResponse[WealthBriefingRead]:
    """Mobile fallback: generate an on-demand briefing using the family's configured text AI."""
    await require_membership(session, current_user.id, family_id)
    try:
        row = await service.generate_briefing_with_family_ai(
            session, family_id, actor_id=current_user.id
        )
    except AiNotConfiguredError as exc:
        raise AppError(ErrorCode.INTERNAL, str(exc), status_code=503) from exc
    except AiError as exc:
        raise AppError(ErrorCode.VALIDATION_ERROR, str(exc), status_code=422) from exc
    await session.commit()
    await session.refresh(row)
    members = await member_map(session, family_id)
    return ok(service.build_briefing_read(row, members))


@router.delete("/briefings/{briefing_id}", response_model=ApiResponse[dict])
async def delete_briefing(
    family_id: UUID,
    briefing_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> ApiResponse[dict]:
    await require_membership(session, current_user.id, family_id)
    row = await session.get(WealthBriefing, briefing_id)
    if row is None or row.family_id != family_id:
        raise AppError(ErrorCode.NOT_FOUND, "研报不存在", status_code=404)
    await session.delete(row)
    await session.commit()
    return ok({"deleted": str(briefing_id)})


@router.get("/decisions", response_model=ApiResponse[list[WealthDecisionRead]])
async def list_decisions(
    family_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
    limit: int = 60,
) -> ApiResponse[list[WealthDecisionRead]]:
    await require_membership(session, current_user.id, family_id)
    rows = await service.list_decisions(session, family_id, limit=min(max(limit, 1), 200))
    members = await member_map(session, family_id)
    return ok([service.build_decision_read(r, members) for r in rows])


@router.post("/decisions", response_model=ApiResponse[WealthDecisionRead], status_code=201)
async def create_decision(
    family_id: UUID,
    payload: WealthDecisionCreate,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> ApiResponse[WealthDecisionRead]:
    await require_membership(session, current_user.id, family_id)
    if payload.briefing_id is not None:
        b = await session.get(WealthBriefing, payload.briefing_id)
        if b is None or b.family_id != family_id:
            raise AppError(ErrorCode.VALIDATION_ERROR, "关联研报不存在", status_code=422)
    if payload.holding_id is not None:
        h = await session.get(WealthHolding, payload.holding_id)
        if h is None or h.family_id != family_id:
            raise AppError(ErrorCode.VALIDATION_ERROR, "关联持仓不存在", status_code=422)
    row = WealthDecision(
        family_id=family_id,
        briefing_id=payload.briefing_id,
        holding_id=payload.holding_id,
        action_type=payload.action_type,
        target_name=payload.target_name.strip(),
        amount=payload.amount,
        rationale=payload.rationale.strip(),
        snapshot_signal=payload.snapshot_signal,
        executed_at=payload.executed_at or datetime.now(UTC),
        created_by=current_user.id,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    members = await member_map(session, family_id)
    return ok(service.build_decision_read(row, members))


@router.delete("/decisions/{decision_id}", response_model=ApiResponse[dict])
async def delete_decision(
    family_id: UUID,
    decision_id: UUID,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> ApiResponse[dict]:
    await require_membership(session, current_user.id, family_id)
    row = await session.get(WealthDecision, decision_id)
    if row is None or row.family_id != family_id:
        raise AppError(ErrorCode.NOT_FOUND, "决策记录不存在", status_code=404)
    await session.delete(row)
    await session.commit()
    return ok({"deleted": str(decision_id)})


# ── Mac Antigravity Agent Sync Endpoints (X-Wealth-Agent-Token) ───────────────


@router.get("/agent/snapshot", response_model=ApiResponse[WealthAgentSnapshot])
async def agent_snapshot(
    family_id: UUID,
    session: SessionDep,
    x_wealth_agent_token: Annotated[str | None, Header(alias="X-Wealth-Agent-Token")] = None,
) -> ApiResponse[WealthAgentSnapshot]:
    _require_agent_token(x_wealth_agent_token)
    await _ensure_family_exists(session, family_id)
    snap = await service.build_agent_snapshot(session, family_id)
    await session.commit()
    return ok(snap)


@router.post(
    "/agent/briefings",
    response_model=ApiResponse[WealthBriefingRead],
    status_code=201,
)
async def agent_push_briefing(
    family_id: UUID,
    payload: WealthBriefingCreate,
    session: SessionDep,
    x_wealth_agent_token: Annotated[str | None, Header(alias="X-Wealth-Agent-Token")] = None,
) -> ApiResponse[WealthBriefingRead]:
    _require_agent_token(x_wealth_agent_token)
    await _ensure_family_exists(session, family_id)
    row = await service.publish_briefing(session, family_id, payload, created_by=None)
    await session.commit()
    await session.refresh(row)
    members = await member_map(session, family_id)
    return ok(service.build_briefing_read(row, members))


@router.post(
    "/agent/watchlist-metrics",
    response_model=ApiResponse[list[WealthWatchRead]],
)
async def agent_push_watchlist_metrics(
    family_id: UUID,
    payload: AgentWatchMetricsRequest,
    session: SessionDep,
    x_wealth_agent_token: Annotated[str | None, Header(alias="X-Wealth-Agent-Token")] = None,
) -> ApiResponse[list[WealthWatchRead]]:
    """Patch historical 10Y PE/PB/ERP percentiles computed by the Mac Antigravity agent."""
    _require_agent_token(x_wealth_agent_token)
    await _ensure_family_exists(session, family_id)
    cfg = await service.get_or_init_config(session, family_id)
    thresholds = ValuationThresholds.model_validate(cfg.valuation_thresholds)

    stmt = select(WealthWatchItem).where(WealthWatchItem.family_id == family_id)
    existing = {w.code.upper(): w for w in (await session.execute(stmt)).scalars().all()}
    now = datetime.now(UTC)

    updated_rows: list[WealthWatchItem] = []
    for patch in payload.items:
        row = existing.get(patch.code.strip().upper())
        if row is None:
            continue
        for field in (
            "pe",
            "pe_percentile_10y",
            "pb",
            "pb_percentile_10y",
            "dividend_yield",
            "china_10y_yield",
            "erp_percentile_10y",
            "ma250_deviation_pct",
            "qdii_premium_pct",
        ):
            val = getattr(patch, field)
            if val is not None:
                setattr(row, field, val)
        row.data_source = patch.data_source
        row.last_synced_at = now
        _recompute_watch_item(row, thresholds, cfg.qdii_max_premium_pct)
        session.add(row)
        updated_rows.append(row)

    await session.commit()
    for row in updated_rows:
        await session.refresh(row)
    return ok([service.build_watch_read(r) for r in updated_rows])


@router.post(
    "/agent/trades",
    response_model=ApiResponse[AgentTradeResponse],
    status_code=201,
)
async def agent_record_trade(
    family_id: UUID,
    payload: AgentTradeRequest,
    session: SessionDep,
    x_wealth_agent_token: Annotated[str | None, Header(alias="X-Wealth-Agent-Token")] = None,
) -> ApiResponse[AgentTradeResponse]:
    """Record a buy/dca/sell trade reported via chat: atomically update holding + decision log."""
    _require_agent_token(x_wealth_agent_token)
    await _ensure_family_exists(session, family_id)
    try:
        holding, decision, created_holding = await service.record_agent_trade(
            session, family_id, payload
        )
    except ValueError as exc:
        raise AppError(ErrorCode.VALIDATION_ERROR, str(exc), status_code=422) from exc
    await session.commit()
    await session.refresh(holding)
    await session.refresh(decision)
    members = await member_map(session, family_id)
    return ok(
        AgentTradeResponse(
            holding=service.build_holding_read(holding, members),
            decision=service.build_decision_read(decision, members),
            created_holding=created_holding,
        )
    )


@router.post(
    "/agent/fundamentals",
    response_model=ApiResponse[list[WealthHoldingRead]],
)
async def agent_push_fundamentals(
    family_id: UUID,
    payload: AgentFundamentalsRequest,
    session: SessionDep,
    x_wealth_agent_token: Annotated[str | None, Header(alias="X-Wealth-Agent-Token")] = None,
) -> ApiResponse[list[WealthHoldingRead]]:
    """Batch-update fundamental status/notes and TP/SL thresholds from latest AI research."""
    _require_agent_token(x_wealth_agent_token)
    await _ensure_family_exists(session, family_id)
    rows = await service.apply_agent_fundamentals(session, family_id, payload.items)
    await session.commit()
    for row in rows:
        await session.refresh(row)
    members = await member_map(session, family_id)
    return ok([service.build_holding_read(r, members) for r in rows])


@router.post(
    "/agent/holdings-fix",
    response_model=ApiResponse[list[WealthHoldingRead]],
)
async def agent_fix_holdings(
    family_id: UUID,
    payload: AgentHoldingFixRequest,
    session: SessionDep,
    x_wealth_agent_token: Annotated[str | None, Header(alias="X-Wealth-Agent-Token")] = None,
) -> ApiResponse[list[WealthHoldingRead]]:
    """Apply targeted holding corrections (e.g. PnL typo / auto_dca_active toggle) via agent."""
    _require_agent_token(x_wealth_agent_token)
    await _ensure_family_exists(session, family_id)
    rows = await service.apply_agent_holding_fixes(session, family_id, payload.items)
    await session.commit()
    for row in rows:
        await session.refresh(row)
    members = await member_map(session, family_id)
    return ok([service.build_holding_read(r, members) for r in rows])
