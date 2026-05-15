"""
DB-based job queue. No external queue required.
Uses PostgreSQL advisory locks for safe concurrent claiming.
"""
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, text
from app.models.job import Job, JobStatus, JobType
from app.core.logging import logger
from datetime import datetime
import uuid


async def create_job(
    db: AsyncSession,
    job_type: JobType,
    payload: dict,
    alert_id: str | None = None,
    issue_id: str | None = None,
) -> Job:
    job = Job(
        type=job_type,
        payload=payload,
        alert_id=uuid.UUID(alert_id) if alert_id else None,
        issue_id=issue_id,
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)
    logger.info("job_created", job_id=str(job.id), type=job_type)
    return job


async def claim_next_job(
    db: AsyncSession, worker_id: str, job_type: JobType | None = None
) -> Job | None:
    """Claim the next pending job atomically using FOR UPDATE SKIP LOCKED."""
    query = (
        select(Job)
        .where(Job.status == JobStatus.PENDING)
        .order_by(Job.created_at.asc())
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if job_type:
        query = query.where(Job.type == job_type)

    result = await db.execute(query)
    job = result.scalar_one_or_none()

    if job:
        job.status = JobStatus.CLAIMED
        job.worker_id = worker_id
        job.claimed_at = datetime.utcnow()
        await db.commit()
        await db.refresh(job)
        logger.info("job_claimed", job_id=str(job.id), worker=worker_id)

    return job


async def update_job_status(
    db: AsyncSession,
    job_id: str,
    status: JobStatus,
    step: str | None = None,
    result: dict | None = None,
    error: str | None = None,
) -> None:
    values: dict = {"status": status, "updated_at": datetime.utcnow()}
    if step:
        values["step"] = step
    if result:
        values["result"] = result
    if error:
        values["error"] = error
    if status in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED):
        values["completed_at"] = datetime.utcnow()

    await db.execute(
        update(Job).where(Job.id == uuid.UUID(job_id)).values(**values)
    )
    await db.commit()
