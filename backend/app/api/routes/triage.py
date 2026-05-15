"""
Triage workflow API:
  GET  /triage/{alert_id}/status     — live triage state (used by ReviewPage)
  POST /triage/{alert_id}/approve    — human approves/edits/rejects draft
  POST /triage/{alert_id}/reanalyse  — inject extra context and re-run ROOT_CAUSE loop
"""
import uuid
import structlog
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update

from app.api.deps import get_db_session
from app.models.alert import Alert, AlertStatus
from app.schemas.triage import TriageApproval
from app.core.audit import record_audit
from app.workflows.events import emit

logger = structlog.get_logger()

router = APIRouter(prefix="/triage", tags=["triage"])


# ─────────────────────────────────────────────────────────────────────────────
# Status endpoint
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/{alert_id}/status")
async def get_triage_status(alert_id: uuid.UUID, db: AsyncSession = Depends(get_db_session)):
    result = await db.execute(select(Alert).where(Alert.id == alert_id))
    alert = result.scalar_one_or_none()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    # draft_issue is stored inside context["draft_issue"] by the worker
    ctx = alert.context or {}
    p1 = ctx.get("phase1_state", {})
    return {
        "alert_id": str(alert.id),
        "status": alert.status,
        "classification": alert.classification,
        "root_cause": alert.root_cause,
        "confidence": alert.confidence,
        "similar_incidents": alert.similar_incidents,
        "draft_issue": ctx.get("draft_issue"),
        "final_payload": ctx.get("final_payload"),
        "gitlab_issue_id": alert.gitlab_issue_id,
        "gitlab_issue_url": alert.gitlab_issue_url,
        "re_analysis_count": p1.get("re_analysis_count", 0),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Approval endpoint — resumes LangGraph workflow
# ─────────────────────────────────────────────────────────────────────────────

@router.post("/{alert_id}/approve")
async def approve_triage(
    alert_id: uuid.UUID,
    approval: TriageApproval,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Human decision after reviewing the AI draft.

    approved → graph resumes at ISSUE_CREATION_NODE
    edited   → graph resumes at ROOT_CAUSE_NODE with user context injected,
               then cycles back to DRAFT_GENERATION_NODE → USER_REVIEW_NODE
    rejected → graph ends cleanly
    """
    result = await db.execute(select(Alert).where(Alert.id == alert_id))
    alert = result.scalar_one_or_none()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    if alert.status not in (AlertStatus.TRIAGED,):
        raise HTTPException(status_code=400, detail="Alert is not awaiting review")

    await record_audit(
        db,
        "alert",
        str(alert_id),
        f"triage_{approval.approval_status}",
        details={"edits": approval.user_edits, "notes": approval.reviewer_notes},
    )

    if approval.approval_status == "rejected":
        alert.status = AlertStatus.FAILED
        await db.commit()
        await emit(str(alert_id), "USER_REVIEW_NODE", "workflow_complete", {"rejected": True})
        return {"status": "rejected", "alert_id": str(alert_id)}

    # Mark as in-progress so the UI knows Phase 2 started
    alert.status = AlertStatus.TRIAGING
    await db.commit()

    # Merge user feedback into user_edits["notes"] so ROOT_CAUSE_NODE picks it up
    merged_edits = {**(approval.user_edits or {})}
    if approval.feedback:
        merged_edits["notes"] = approval.feedback
        merged_edits["user_feedback"] = approval.feedback

    # Resume the graph in a background task (keeps the HTTP response fast)
    background_tasks.add_task(
        _resume_triage_graph,
        alert_id=str(alert_id),
        approval_status=approval.approval_status,
        user_edits=merged_edits,
    )

    return {"status": approval.approval_status, "alert_id": str(alert_id)}


# ─────────────────────────────────────────────────────────────────────────────
# Background task: resume the graph
# ─────────────────────────────────────────────────────────────────────────────

async def _resume_triage_graph(alert_id: str, approval_status: str, user_edits: dict) -> None:
    """
    Phase 2: run post-approval nodes directly using state reconstructed from DB.

    MemorySaver is in-process only and can't resume across worker→API process
    boundaries, so we load Phase 1 state from alert.context and call the node
    functions directly rather than using graph.aupdate_state / ainvoke.

    approved → ISSUE_CREATION_NODE (creates GitLab issue, emits workflow_complete)
    edited   → ROOT_CAUSE_NODE → DRAFT_GENERATION_NODE → USER_REVIEW_NODE checkpoint
               (re-queues alert as TRIAGED for another review cycle)
    """
    from app.database import AsyncSessionLocal
    from app.models.alert import Alert, AlertStatus
    from app.workflows.triage import ROOT_CAUSE_NODE, DRAFT_GENERATION_NODE, USER_REVIEW_NODE, ISSUE_CREATION_NODE
    from sqlalchemy import select

    async with AsyncSessionLocal() as db:
        result = await db.execute(select(Alert).where(Alert.id == uuid.UUID(alert_id)))
        alert = result.scalar_one_or_none()
        if not alert:
            logger.warning("resume_triage_alert_not_found", alert_id=alert_id)
            return

        ctx = alert.context or {}
        p1 = ctx.get("phase1_state", {})

        # Reconstruct full TriageState from persisted DB fields
        state: dict = {
            "alert_id": alert_id,
            "raw_alert": alert.raw_payload or {},
            "user_input": "",
            "context": ctx.get("enriched_data", {}),
            "enriched_data": ctx.get("enriched_data", {}),
            "classification": p1.get("classification", ""),
            "similar_incidents": p1.get("similar_incidents", alert.similar_incidents or []),
            "root_cause": p1.get("root_cause", ""),
            "confidence": p1.get("confidence", alert.confidence or 0.0),
            "draft_issue": ctx.get("draft_issue", {}),
            "final_payload": ctx.get("final_payload", {}),
            "user_edits": user_edits,
            "approval_status": approval_status,
            "gitlab_issue": {},
            "re_analysis_count": p1.get("re_analysis_count", 0),
        }

        if approval_status == "edited":
            # Re-run analysis with user context, then pause for another review
            state = await ROOT_CAUSE_NODE(state)
            state = await DRAFT_GENERATION_NODE(state)

            updated_ctx = {
                **ctx,
                "draft_issue": state.get("draft_issue", {}),
                "final_payload": state.get("final_payload", {}),
                "phase1_state": {
                    **p1,
                    "root_cause": state.get("root_cause", ""),
                    "confidence": state.get("confidence", 0.0),
                    "re_analysis_count": state.get("re_analysis_count", 0),
                },
            }
            await db.execute(
                update(Alert)
                .where(Alert.id == uuid.UUID(alert_id))
                .values(
                    status=AlertStatus.TRIAGED,
                    root_cause={"primary_cause": state.get("root_cause", ""), "source": "ai"},
                    confidence=state.get("confidence", 0.0),
                    context=updated_ctx,
                )
            )
            await db.commit()
            # Emit checkpoint so frontend redirects user back to ReviewPage
            await USER_REVIEW_NODE(state)

        elif approval_status == "approved":
            state = await ISSUE_CREATION_NODE(state)
            gitlab_issue = state.get("gitlab_issue", {})
            await db.execute(
                update(Alert)
                .where(Alert.id == uuid.UUID(alert_id))
                .values(
                    gitlab_issue_id=gitlab_issue.get("iid"),
                    gitlab_issue_url=gitlab_issue.get("web_url"),
                    status=AlertStatus.ISSUE_CREATED if gitlab_issue else AlertStatus.FAILED,
                )
            )
            await db.commit()

        logger.info(
            "resume_triage_complete",
            alert_id=alert_id,
            approval_status=approval_status,
        )
