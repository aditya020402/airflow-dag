"""
Event emitter for LangGraph workflow nodes.
Writes to workflow_events table; backend WebSocket polls this table
so the frontend sees live node-by-node progress.
"""
import structlog

_logger = structlog.get_logger()


async def emit(alert_id: str, node_name: str, event_type: str, data: dict | None = None) -> None:
    """
    Persist a workflow event so the WebSocket poller can forward it to connected clients.
    Called from inside every LangGraph node.
    """
    try:
        from app.database import AsyncSessionLocal
        from app.models.workflow_event import WorkflowEvent

        async with AsyncSessionLocal() as db:
            ev = WorkflowEvent(
                alert_id=str(alert_id),
                event_type=event_type,
                node_name=node_name,
                data=data or {},
            )
            db.add(ev)
            await db.commit()
    except Exception as exc:
        _logger.warning("event_emit_failed", node=node_name, error=str(exc))
