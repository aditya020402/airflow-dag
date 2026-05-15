"""
Base processor with job claiming, status updates, and error handling.
"""
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy import select, update
from worker.config import get_settings
from app.models.job import Job, JobStatus, JobType
from app.models.user import User  # noqa: F401 — FK resolution for Execution.triggered_by
from app.services.job_service import claim_next_job, update_job_status
import structlog
import traceback
from datetime import datetime

logger = structlog.get_logger()
settings = get_settings()

engine = create_async_engine(
    settings.database_url,
    pool_size=5,
    max_overflow=10,
    pool_pre_ping=True,
)
AsyncSessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


class BaseProcessor:
    job_type: JobType

    def __init__(self, worker_id: str):
        self.worker_id = worker_id

    async def process_next(self) -> bool:
        """Claim and process one job. Returns True if a job was processed."""
        async with AsyncSessionLocal() as db:
            job = await claim_next_job(db, self.worker_id, self.job_type)
            if not job:
                return False

            job_id = str(job.id)
            logger.info("job_processing_start", job_id=job_id, type=self.job_type, worker=self.worker_id)

            try:
                await update_job_status(db, job_id, JobStatus.RUNNING)
                result = await self.process(db, job)
                await update_job_status(db, job_id, JobStatus.COMPLETED, result=result)
                logger.info("job_processing_complete", job_id=job_id)
                return True
            except Exception as e:
                error_msg = f"{type(e).__name__}: {e}\n{traceback.format_exc()}"
                logger.error("job_processing_failed", job_id=job_id, error=str(e))

                # Retry logic
                if job.retry_count < job.max_retries:
                    await update_job_status(
                        db, job_id, JobStatus.PENDING,
                        error=error_msg,
                    )
                    # Reset to pending for retry
                    from sqlalchemy import update as sql_update
                    import uuid
                    await db.execute(
                        sql_update(Job)
                        .where(Job.id == uuid.UUID(job_id))
                        .values(status=JobStatus.PENDING, retry_count=job.retry_count + 1, worker_id=None)
                    )
                    await db.commit()
                else:
                    await update_job_status(db, job_id, JobStatus.FAILED, error=error_msg)
                    # Emit a workflow-level error event so the frontend WebSocket closes cleanly
                    alert_id = job.payload.get("alert_id") if job.payload else None

                    # Resolution jobs carry issue_id / execution_id, not alert_id —
                    # look up the alert through the Execution record.
                    if not alert_id and job.payload:
                        execution_id = job.payload.get("execution_id")
                        issue_id = job.payload.get("issue_id")
                        try:
                            from sqlalchemy import select as _sel
                            from app.models.execution import Execution
                            from app.models.alert import Alert
                            async with AsyncSessionLocal() as lookup_db:
                                if execution_id:
                                    r = await lookup_db.execute(
                                        _sel(Execution).where(
                                            Execution.id == uuid.UUID(execution_id)
                                        )
                                    )
                                    exec_row = r.scalar_one_or_none()
                                    if exec_row and exec_row.alert_id:
                                        alert_id = str(exec_row.alert_id)
                                if not alert_id and issue_id and str(issue_id).isdigit():
                                    r = await lookup_db.execute(
                                        _sel(Alert).where(
                                            Alert.gitlab_issue_id == int(issue_id)
                                        )
                                    )
                                    alert_row = r.scalar_one_or_none()
                                    if alert_row:
                                        alert_id = str(alert_row.id)
                        except Exception:
                            pass

                    if alert_id:
                        try:
                            from app.workflows.events import emit
                            await emit(alert_id, "WORKFLOW", "node_error", {"msg": str(e)})
                        except Exception:
                            pass

                return True

    async def process(self, db: AsyncSession, job: Job) -> dict:
        raise NotImplementedError
