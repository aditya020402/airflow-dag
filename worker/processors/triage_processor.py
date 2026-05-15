"""
Triage processor: runs Phase 1 of the triage LangGraph workflow.

Phase 1 (automated):
  INGEST_NODE → CONTEXT_AGGREGATION_NODE → CLASSIFICATION_NODE
  → SIMILARITY_SEARCH_NODE → ROOT_CAUSE_NODE → DRAFT_GENERATION_NODE
  → [graph pauses BEFORE USER_REVIEW_NODE due to interrupt_before]

After the graph pauses, this processor:
  1. Emits the USER_REVIEW_NODE checkpoint event so the frontend shows the gate
  2. Saves full Phase 1 state into alert.context for cross-process Phase 2 resume
  3. Marks the alert as TRIAGED
"""

import uuid
import structlog
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update

from app.models.job import Job, JobType
from app.models.alert import Alert, AlertStatus
from app.workflows.triage import create_triage_graph
from app.workflows.events import emit
from worker.processors.base_processor import BaseProcessor
from worker.config import get_settings

logger = structlog.get_logger()
settings = get_settings()


class TriageProcessor(BaseProcessor):
    job_type = JobType.TRIAGE

    async def process(self, db: AsyncSession, job: Job) -> dict:
        alert_id = job.payload.get("alert_id")
        if not alert_id:
            raise ValueError("Job payload missing alert_id")

        result = await db.execute(select(Alert).where(Alert.id == uuid.UUID(alert_id)))
        alert = result.scalar_one_or_none()
        if not alert:
            raise ValueError(f"Alert {alert_id} not found")

        alert.status = AlertStatus.TRIAGING
        await db.commit()

        initial_state = {
            "alert_id": alert_id,
            "raw_alert": alert.raw_payload or {},
            "user_input": "",
            "context": {},
            "enriched_data": {},
            "classification": "",
            "similar_incidents": [],
            "root_cause": "",
            "confidence": 0.0,
            "draft_issue": {},
            "final_payload": {},
            "user_edits": {},
            "approval_status": "pending",
            "gitlab_issue": {},
            "re_analysis_count": 0,
        }

        graph = create_triage_graph()
        thread_config = {"configurable": {"thread_id": f"triage-{alert_id}"}}

        # Stream Phase 1 nodes — pauses BEFORE USER_REVIEW_NODE
        async for chunk in graph.astream(initial_state, config=thread_config):
            for node_name, node_output in chunk.items():
                if node_name == "__interrupt__":
                    continue
                await _save_intermediate(db, alert_id, node_output)

        # Read final interrupted state snapshot
        snapshot = await graph.aget_state(thread_config)
        final: dict = snapshot.values if snapshot else {}

        # Emit the USER_REVIEW_NODE checkpoint — USER_REVIEW_NODE never runs during Phase 1
        # (interrupt_before prevents it), so we emit the checkpoint event here instead.
        await emit(
            alert_id,
            "USER_REVIEW_NODE",
            "checkpoint",
            {
                "msg": "Awaiting human review — approve, add context, or reject",
                "draft_title": final.get("draft_issue", {}).get("title", ""),
                "root_cause": final.get("root_cause", ""),
                "confidence": final.get("confidence", 0.0),
            },
        )

        # Persist complete Phase 1 state to alert.context so API can resume cross-process
        normalised = final.get("raw_alert", {})
        ctx = {
            **(alert.context or {}),
            "draft_issue": final.get("draft_issue", {}),
            "final_payload": final.get("final_payload", {}),
            "enriched_data": final.get("enriched_data", {}),
            "phase1_state": {
                "classification": final.get("classification", ""),
                "root_cause": final.get("root_cause", ""),
                "confidence": final.get("confidence", 0.0),
                "similar_incidents": final.get("similar_incidents", []),
                "re_analysis_count": final.get("re_analysis_count", 0),
            },
        }

        await db.execute(
            update(Alert)
            .where(Alert.id == uuid.UUID(alert_id))
            .values(
                status=AlertStatus.TRIAGED,
                title=normalised.get("title") or alert.title,
                severity=normalised.get("severity") or alert.severity,
                affected_service=normalised.get("service") or alert.affected_service,
                affected_environment=normalised.get("environment") or alert.affected_environment,
                # Alert model stores these as JSONB dicts; wrap the string values
                classification={
                    "full": final.get("classification", ""),
                    "category": final.get("classification", "").split(".")[0],
                    "subcategory": final.get("classification", "").split(".")[-1],
                },
                root_cause={
                    "primary_cause": final.get("root_cause", ""),
                    "source": "ai",
                },
                confidence=final.get("confidence", 0.0),
                similar_incidents=final.get("similar_incidents", []),
                context=ctx,
            )
        )
        await db.commit()

        logger.info(
            "triage_phase1_complete",
            alert_id=alert_id,
            confidence=final.get("confidence"),
            classification=final.get("classification"),
        )
        return {
            "alert_id": alert_id,
            "confidence": final.get("confidence"),
            "classification": final.get("classification"),
        }


async def _save_intermediate(db: AsyncSession, alert_id: str, node_output: dict) -> None:
    """Incrementally update alert fields as nodes complete during Phase 1."""
    updates: dict = {}

    if node_output.get("classification"):
        cls = node_output["classification"]
        updates["classification"] = {
            "full": cls,
            "category": cls.split(".")[0],
            "subcategory": cls.split(".")[-1],
        }
    if node_output.get("root_cause"):
        updates["root_cause"] = {
            "primary_cause": node_output["root_cause"],
            "source": "ai",
        }
    if node_output.get("confidence") is not None:
        updates["confidence"] = float(node_output["confidence"])
    if node_output.get("similar_incidents") is not None:
        updates["similar_incidents"] = node_output["similar_incidents"]

    if updates:
        await db.execute(
            update(Alert).where(Alert.id == uuid.UUID(alert_id)).values(**updates)
        )
        await db.commit()
