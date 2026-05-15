from sqlalchemy.ext.asyncio import AsyncSession
from app.models.audit import AuditLog

async def record_audit(
    db: AsyncSession,
    entity_type: str,
    entity_id: str,
    action: str,
    actor: str | None = None,
    details: dict | None = None,
):
    log = AuditLog(
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        actor=actor,
        details=details,
    )
    db.add(log)
    await db.commit()
