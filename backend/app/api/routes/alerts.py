"""
Alert ingestion and status API.
"""
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from app.api.deps import get_db_session
from app.models.alert import Alert, AlertStatus, AlertSource
from app.models.job import JobType
from app.schemas.alert import (
    ManualAlertInput, BigPandaAlert, AlertResponse, AlertListResponse
)
from app.services.job_service import create_job
from app.core.audit import record_audit
from app.core.logging import logger
import uuid

router = APIRouter(prefix="/alerts", tags=["alerts"])


@router.post("/manual", response_model=AlertResponse, status_code=201)
async def ingest_manual_alert(
    payload: ManualAlertInput,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db_session),
):
    alert = Alert(
        source=AlertSource.MANUAL,
        raw_payload=payload.model_dump(),
        title=payload.title,
        severity=payload.severity,
        affected_service=payload.affected_service,
        affected_environment=payload.affected_environment,
        status=AlertStatus.PENDING,
    )
    db.add(alert)
    await db.commit()
    await db.refresh(alert)

    await create_job(db, JobType.TRIAGE, {"alert_id": str(alert.id)}, alert_id=str(alert.id))
    await record_audit(db, "alert", str(alert.id), "created", details={"source": "manual"})

    logger.info("alert_ingested", alert_id=str(alert.id), source="manual")
    return alert


@router.post("/bigpanda", response_model=AlertResponse, status_code=201)
async def ingest_bigpanda_alert(
    payload: BigPandaAlert,
    db: AsyncSession = Depends(get_db_session),
):
    existing = await db.execute(
        select(Alert).where(Alert.external_id == payload.id)
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Alert already ingested")

    alert = Alert(
        external_id=payload.id,
        source=AlertSource.BIGPANDA,
        raw_payload=payload.model_dump(),
        title=f"[BigPanda] {payload.check or payload.description or payload.id}",
        severity=_map_bigpanda_severity(payload.status),
        affected_service=payload.service,
        affected_environment=payload.environment,
        status=AlertStatus.PENDING,
    )
    db.add(alert)
    await db.commit()
    await db.refresh(alert)

    await create_job(db, JobType.TRIAGE, {"alert_id": str(alert.id)}, alert_id=str(alert.id))
    logger.info("alert_ingested", alert_id=str(alert.id), source="bigpanda")
    return alert


@router.get("/{alert_id}", response_model=AlertResponse)
async def get_alert(alert_id: uuid.UUID, db: AsyncSession = Depends(get_db_session)):
    result = await db.execute(select(Alert).where(Alert.id == alert_id))
    alert = result.scalar_one_or_none()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    return alert


@router.get("", response_model=AlertListResponse)
async def list_alerts(
    page: int = 1,
    page_size: int = 20,
    status: str | None = None,
    db: AsyncSession = Depends(get_db_session),
):
    query = select(Alert).order_by(Alert.created_at.desc())
    count_query = select(func.count()).select_from(Alert)

    if status:
        query = query.where(Alert.status == status)
        count_query = count_query.where(Alert.status == status)

    total = (await db.execute(count_query)).scalar()
    alerts = (await db.execute(query.offset((page - 1) * page_size).limit(page_size))).scalars().all()

    return AlertListResponse(items=list(alerts), total=total, page=page, page_size=page_size)


def _map_bigpanda_severity(status: str) -> str:
    mapping = {"critical": "critical", "warning": "medium", "ok": "low"}
    return mapping.get(status.lower(), "medium")
