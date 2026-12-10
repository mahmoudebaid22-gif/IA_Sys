"""Dynamic Dashboard KPI Catalog & Saved Filter Card Configuration API."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.deps import AuthenticatedUser, get_db, require_permission
from backend.app.models.entities import AuditEvent, DashboardKpiConfig, utcnow
from backend.app.services.kpi_registry import (
    KPI_METRIC_MAP,
    ensure_default_kpi_configs,
    get_catalog_dicts,
    parse_filters_json,
)

router = APIRouter(prefix="/dashboard-kpis", tags=["dashboard-kpis"])


def _require_kpi_admin(current_user: AuthenticatedUser = Depends(require_permission("audit.view"))) -> AuthenticatedUser:
    if current_user.role_key not in ("admin", "quality_manager"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admin or quality_manager may customize dashboard KPIs.",
        )
    return current_user


def _validate_filters(metric_key: str, filters: dict[str, Any] | None) -> str:
    mdef = KPI_METRIC_MAP.get(metric_key)
    if not mdef:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Unknown metric_key: {metric_key}")
    cleaned: dict[str, Any] = {}
    for k, v in (filters or {}).items():
        if v is None or v == "":
            continue
        if k not in mdef.supported_filters:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Filter '{k}' is not supported for metric '{metric_key}'. Allowed: {list(mdef.supported_filters)}",
            )
        if k in ("factory_id", "department_id"):
            try:
                cleaned[k] = int(v)
            except (ValueError, TypeError):
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Invalid integer for {k}")
        else:
            cleaned[k] = str(v).strip()
    return json.dumps(cleaned, ensure_ascii=False)


class KpiCatalogItemOut(BaseModel):
    key: str
    name_ar: str
    name_en: str
    category: str
    unit: str
    direction: str
    default_green_threshold: float
    default_yellow_threshold: float
    supported_filters: list[str]
    default_visible: bool


class KpiConfigOut(BaseModel):
    id: int
    metric_key: str
    custom_title_ar: str
    custom_title_en: str
    is_visible: bool
    display_order: int
    green_threshold: float | None
    yellow_threshold: float | None
    filters: dict[str, Any]
    updated_by_user_id: int | None
    updated_at: str


class KpiConfigCreateIn(BaseModel):
    metric_key: str
    custom_title_ar: str = ""
    custom_title_en: str = ""
    is_visible: bool = True
    display_order: int = 99
    green_threshold: float | None = None
    yellow_threshold: float | None = None
    filters: dict[str, Any] = Field(default_factory=dict)


class KpiConfigUpdateItemIn(BaseModel):
    id: int
    custom_title_ar: str | None = None
    custom_title_en: str | None = None
    is_visible: bool
    display_order: int
    green_threshold: float | None = None
    yellow_threshold: float | None = None
    filters: dict[str, Any] | None = None


class KpiConfigsBulkUpdateIn(BaseModel):
    configs: list[KpiConfigUpdateItemIn]


def _serialize_config(cfg: DashboardKpiConfig) -> KpiConfigOut:
    return KpiConfigOut(
        id=cfg.id,
        metric_key=cfg.metric_key,
        custom_title_ar=cfg.custom_title_ar or "",
        custom_title_en=cfg.custom_title_en or "",
        is_visible=bool(cfg.is_visible),
        display_order=int(cfg.display_order),
        green_threshold=cfg.green_threshold,
        yellow_threshold=cfg.yellow_threshold,
        filters=parse_filters_json(cfg.filters_json),
        updated_by_user_id=cfg.updated_by_user_id,
        updated_at=cfg.updated_at.isoformat() if cfg.updated_at else "",
    )


@router.get("/catalog", response_model=list[KpiCatalogItemOut])
def list_kpi_catalog(
    current_user: AuthenticatedUser = Depends(require_permission("audit.view")),
):
    return [KpiCatalogItemOut(**m) for m in get_catalog_dicts()]


@router.get("/configs", response_model=list[KpiConfigOut])
def list_kpi_configs(
    current_user: AuthenticatedUser = Depends(require_permission("audit.view")),
    db: Session = Depends(get_db),
):
    rows = ensure_default_kpi_configs(db, current_user.organization_id)
    return [_serialize_config(r) for r in rows]


@router.post("/configs", response_model=KpiConfigOut, status_code=status.HTTP_201_CREATED)
def create_saved_filter_kpi_card(
    payload: KpiConfigCreateIn,
    current_user: AuthenticatedUser = Depends(_require_kpi_admin),
    db: Session = Depends(get_db),
):
    ensure_default_kpi_configs(db, current_user.organization_id)
    mdef = KPI_METRIC_MAP.get(payload.metric_key)
    if not mdef:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unknown metric_key: {payload.metric_key}",
        )
    filters_str = _validate_filters(payload.metric_key, payload.filters)
    cfg = DashboardKpiConfig(
        organization_id=current_user.organization_id,
        metric_key=payload.metric_key,
        custom_title_ar=payload.custom_title_ar.strip()[:200],
        custom_title_en=payload.custom_title_en.strip()[:200],
        is_visible=payload.is_visible,
        display_order=payload.display_order,
        green_threshold=payload.green_threshold if payload.green_threshold is not None else mdef.default_green_threshold,
        yellow_threshold=payload.yellow_threshold if payload.yellow_threshold is not None else mdef.default_yellow_threshold,
        filters_json=filters_str,
        updated_by_user_id=current_user.id,
        updated_at=utcnow(),
    )
    db.add(cfg)
    db.flush()
    db.add(
        AuditEvent(
            organization_id=current_user.organization_id,
            actor_user_id=current_user.id,
            action="DASHBOARD_KPI_CARD_CREATED",
            entity_type="dashboard_kpi_config",
            entity_id=str(cfg.id),
            details_json=json.dumps({"metric_key": cfg.metric_key, "filters": payload.filters}, ensure_ascii=False),
        )
    )
    db.commit()
    db.refresh(cfg)
    return _serialize_config(cfg)


@router.put("/configs", response_model=list[KpiConfigOut])
def bulk_update_kpi_configs(
    payload: KpiConfigsBulkUpdateIn,
    current_user: AuthenticatedUser = Depends(_require_kpi_admin),
    db: Session = Depends(get_db),
):
    existing = ensure_default_kpi_configs(db, current_user.organization_id)
    by_id = {c.id: c for c in existing}

    updated_ids: list[int] = []
    for item in payload.configs:
        cfg = by_id.get(item.id)
        if not cfg:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"KPI config #{item.id} not found")
        cfg.is_visible = bool(item.is_visible)
        cfg.display_order = int(item.display_order)
        if item.custom_title_ar is not None:
            cfg.custom_title_ar = item.custom_title_ar.strip()[:200]
        if item.custom_title_en is not None:
            cfg.custom_title_en = item.custom_title_en.strip()[:200]
        cfg.green_threshold = item.green_threshold
        cfg.yellow_threshold = item.yellow_threshold
        if item.filters is not None:
            cfg.filters_json = _validate_filters(cfg.metric_key, item.filters)
        cfg.updated_by_user_id = current_user.id
        cfg.updated_at = utcnow()
        updated_ids.append(cfg.id)

    db.add(
        AuditEvent(
            organization_id=current_user.organization_id,
            actor_user_id=current_user.id,
            action="DASHBOARD_KPI_CONFIGS_UPDATED",
            entity_type="dashboard_kpi_config",
            entity_id="bulk",
            details_json=json.dumps({"updated_count": len(updated_ids)}, ensure_ascii=False),
        )
    )
    db.commit()

    refreshed = (
        db.execute(
            select(DashboardKpiConfig)
            .where(DashboardKpiConfig.organization_id == current_user.organization_id)
            .order_by(DashboardKpiConfig.display_order.asc(), DashboardKpiConfig.id.asc())
        )
        .scalars()
        .all()
    )
    return [_serialize_config(r) for r in refreshed]


@router.delete("/configs/{config_id}")
def delete_kpi_config_card(
    config_id: int,
    current_user: AuthenticatedUser = Depends(_require_kpi_admin),
    db: Session = Depends(get_db),
):
    cfg = db.execute(
        select(DashboardKpiConfig).where(
            DashboardKpiConfig.id == config_id,
            DashboardKpiConfig.organization_id == current_user.organization_id,
        )
    ).scalar_one_or_none()
    if not cfg:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="KPI config card not found")
    metric_key = cfg.metric_key
    db.delete(cfg)
    db.add(
        AuditEvent(
            organization_id=current_user.organization_id,
            actor_user_id=current_user.id,
            action="DASHBOARD_KPI_CARD_DELETED",
            entity_type="dashboard_kpi_config",
            entity_id=str(config_id),
            details_json=json.dumps({"metric_key": metric_key}, ensure_ascii=False),
        )
    )
    db.commit()
    return {"status": "deleted", "id": config_id}
