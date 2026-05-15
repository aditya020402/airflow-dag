"""
WebSocket endpoint — streams live workflow events to the browser.

Strategy: poll workflow_events table every 500 ms for new rows, push each
to the connected client.  No Redis/pub-sub needed; works across processes.

The connection stays open until the client disconnects — never closed server-side
on workflow_complete.  Closing on workflow_complete caused a 2-second reconnect gap
during which new events (especially from the next resolution run) were missed and
the frontend showed "Waiting for pipeline to start..." despite active progress.
"""
import asyncio
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import select
from app.database import AsyncSessionLocal
from app.models.workflow_event import WorkflowEvent

router = APIRouter(tags=["websockets"])


@router.websocket("/ws/alerts/{alert_id}")
async def alert_workflow_ws(websocket: WebSocket, alert_id: str) -> None:
    """
    Connect to receive real-time triage/resolution events for a specific alert.
    The client receives JSON objects:
      { "id": int, "type": str, "node": str, "data": dict, "timestamp": str }
    """
    await websocket.accept()
    last_seen_id = 0

    try:
        # Replay any events that already exist (page reload / reconnect)
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(WorkflowEvent)
                .where(WorkflowEvent.alert_id == str(alert_id))
                .order_by(WorkflowEvent.id)
            )
            for ev in result.scalars():
                await websocket.send_json(_serialize(ev))
                last_seen_id = ev.id

        # Signal to the client that all historical events have been replayed.
        await websocket.send_json({"type": "replay_complete", "watermark": last_seen_id})

        # Stream new events indefinitely until the client disconnects.
        # Use a fresh session per poll so each SELECT starts a new transaction
        # and sees all rows committed by other processes (worker, background tasks).
        while True:
            async with AsyncSessionLocal() as db:
                result = await db.execute(
                    select(WorkflowEvent)
                    .where(WorkflowEvent.alert_id == str(alert_id))
                    .where(WorkflowEvent.id > last_seen_id)
                    .order_by(WorkflowEvent.id)
                    .limit(50)
                )
                new_events = result.scalars().all()

            for ev in new_events:
                await websocket.send_json(_serialize(ev))
                last_seen_id = ev.id

            await asyncio.sleep(0.5)

    except WebSocketDisconnect:
        pass
    except Exception:
        try:
            await websocket.close()
        except Exception:
            pass


def _serialize(ev: WorkflowEvent) -> dict:
    return {
        "id": ev.id,
        "type": ev.event_type,
        "node": ev.node_name,
        "data": ev.data,
        "timestamp": ev.created_at.isoformat(),
    }
