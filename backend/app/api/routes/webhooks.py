"""
BigPanda webhook receiver.
"""
from fastapi import APIRouter, Request, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.deps import get_db_session
from app.schemas.alert import BigPandaAlert
from app.models.alert import Alert, AlertSource, AlertStatus
from app.models.job import JobType
from app.services.job_service import create_job

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post("/bigpanda")
async def bigpanda_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db_session),
):
    """Receive BigPanda webhook alerts."""
    body = await request.json()

    # BigPanda sends batches of incidents
    incidents = body.get("incidents", [body])
    created = []

    for incident in incidents:
        try:
            alert = Alert(
                external_id=str(incident.get("id", "")),
                source=AlertSource.BIGPANDA,
                raw_payload=incident,
                title=f"[BigPanda] {incident.get('check', incident.get('description', 'Unknown'))}",
                severity=_map_status(incident.get("status", "warning")),
                affected_service=incident.get("service"),
                affected_environment=incident.get("environment"),
                status=AlertStatus.PENDING,
            )
            db.add(alert)
            await db.flush()
            await create_job(db, JobType.TRIAGE, {"alert_id": str(alert.id)}, alert_id=str(alert.id))
            created.append(str(alert.id))
        except Exception:
            pass

    await db.commit()
    return {"accepted": len(created), "alert_ids": created}


def _map_status(status: str) -> str:
    return {"critical": "critical", "warning": "high", "ok": "low"}.get(status.lower(), "medium")
