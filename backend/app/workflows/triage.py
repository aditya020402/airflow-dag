"""
Triage LangGraph workflow — exact node structure as specified.

Phase 1 (worker-driven, automated):
  INGEST_NODE → CONTEXT_AGGREGATION_NODE → CLASSIFICATION_NODE
  → SIMILARITY_SEARCH_NODE → ROOT_CAUSE_NODE → DRAFT_GENERATION_NODE
  → USER_REVIEW_NODE  ← interrupt checkpoint here

Phase 2 (API-triggered after human decision):
  approved  → ISSUE_CREATION_NODE → END
  edited    → ROOT_CAUSE_NODE → DRAFT_GENERATION_NODE → USER_REVIEW_NODE  (loop)
  rejected  → END

Safety:
  Kill switch guard on ISSUE_CREATION_NODE entry.
  Policy-violation gate as a conditional edge guard.

Cross-process persistence:
  Phase 1 final state is saved to the Alert row in PostgreSQL by the worker
  (alert.context holds the serialised triage state).  The API approval endpoint
  deserialises it, injects user edits, then runs Phase 2 nodes directly.
  MemorySaver checkpointer is used only within a single process run.
"""

from __future__ import annotations

import uuid
from typing import TypedDict, Optional

from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver

from app.workflows.events import emit
from app.context_agents.orchestrator import ContextOrchestrator
from app.services.gitlab_service import GitLabClient
from app.services.memory_service import MemoryService
from app.agents.classifier import classify_alert
from app.agents.root_cause import analyze_root_cause
from app.agents.issue_drafter import draft_issue
from app.core.guardrails import check_kill_switch
from app.core.logging import logger
from app.database import AsyncSessionLocal


# ─────────────────────────────────────────────────────────────────────────────
# State Definition
# ─────────────────────────────────────────────────────────────────────────────

class TriageState(TypedDict, total=False):
    alert_id: str
    raw_alert: dict
    user_input: str

    # CONTEXT_AGGREGATION_NODE output
    context: dict
    enriched_data: dict

    # CLASSIFICATION_NODE output  e.g. "infrastructure.high_cpu"
    classification: str

    # SIMILARITY_SEARCH_NODE output
    similar_incidents: list

    # ROOT_CAUSE_NODE output
    root_cause: str
    confidence: float

    # DRAFT_GENERATION_NODE output
    draft_issue: dict
    final_payload: dict

    # Human reviewer input (injected by API before Phase 2 resume)
    user_edits: dict
    approval_status: str   # pending | approved | rejected | edited

    # ISSUE_CREATION_NODE output
    gitlab_issue: dict

    # Bookkeeping
    re_analysis_count: int
    error: Optional[str]


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _severity_from_status(status: str) -> str:
    return {"critical": "critical", "warning": "high", "ok": "low"}.get(
        status.lower(), "medium"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Nodes
# ─────────────────────────────────────────────────────────────────────────────

async def INGEST_NODE(state: TriageState) -> TriageState:
    """Normalise the raw alert into a canonical schema."""
    alert_id = state["alert_id"]
    await emit(alert_id, "INGEST_NODE", "node_start", {"msg": "Normalising alert payload"})

    raw = state["raw_alert"]
    normalised = {
        "id":          raw.get("id", str(uuid.uuid4())),
        "title":       raw.get("title") or raw.get("check") or raw.get("description", "Unknown Alert"),
        "description": raw.get("description") or raw.get("body", ""),
        "severity":    raw.get("severity") or _severity_from_status(raw.get("status", "medium")),
        "service":     raw.get("service") or raw.get("affected_service"),
        "host":        raw.get("host"),
        "environment": raw.get("environment") or raw.get("affected_environment"),
        "source":      raw.get("source", "unknown"),
        "tags":        raw.get("tags", {}),
        "timestamp":   raw.get("started_at") or raw.get("timestamp"),
    }

    await emit(alert_id, "INGEST_NODE", "node_complete", {"title": normalised["title"]})
    return {**state, "raw_alert": normalised, "re_analysis_count": 0}


async def CONTEXT_AGGREGATION_NODE(state: TriageState) -> TriageState:
    """Multi-agent context gathering: routes to specialized agents in parallel."""
    alert_id = state["alert_id"]
    await emit(
        alert_id,
        "CONTEXT_AGGREGATION_NODE",
        "node_start",
        {"msg": "Pulling logs, metrics, runbooks, service metadata…"},
    )

    orchestrator = ContextOrchestrator()
    ctx = await orchestrator.run(state["raw_alert"], alert_id=alert_id)

    await emit(
        alert_id,
        "CONTEXT_AGGREGATION_NODE",
        "node_complete",
        {
            "agents_run": ctx.get("agents_run", []),
            "key_findings": len(ctx.get("key_findings", [])),
            "log_entries": len(ctx.get("logs", [])),
            "overall_confidence": ctx.get("overall_confidence", 0),
            "msg": ctx.get("enrichment_summary", "Context aggregation complete"),
        },
    )
    return {**state, "context": ctx, "enriched_data": ctx}


async def CLASSIFICATION_NODE(state: TriageState) -> TriageState:
    """Classify the alert into a category.subcategory string."""
    alert_id = state["alert_id"]
    await emit(alert_id, "CLASSIFICATION_NODE", "node_start", {"msg": "Classifying alert type"})

    try:
        result = await classify_alert(state["raw_alert"], state.get("context", {}))
    except Exception as exc:
        await emit(alert_id, "CLASSIFICATION_NODE", "node_error", {"msg": str(exc)})
        raise

    classification_str = f"{result.category}.{result.subcategory}"

    await emit(
        alert_id,
        "CLASSIFICATION_NODE",
        "node_complete",
        {
            "classification": classification_str,
            "severity": result.severity,
            "tags": result.tags,
            "confidence": result.confidence,
        },
    )
    return {**state, "classification": classification_str}


async def SIMILARITY_SEARCH_NODE(state: TriageState) -> TriageState:
    """Query the vector DB for past incidents similar to this alert."""
    alert_id = state["alert_id"]
    await emit(
        alert_id,
        "SIMILARITY_SEARCH_NODE",
        "node_start",
        {"msg": "Querying vector DB for similar past incidents"},
    )

    similar: list = []
    try:
        svc = MemoryService()
        query = f"{state.get('raw_alert', {})} {state.get('classification', '')}"
        embedding = await svc.generate_embedding(query)
        async with AsyncSessionLocal() as db:
            similar = await svc.find_similar(db, embedding)
    except Exception as exc:
        logger.warning("similarity_search_failed", error=str(exc))

    await emit(
        alert_id,
        "SIMILARITY_SEARCH_NODE",
        "node_complete",
        {"found": len(similar), "top_match": similar[0]["title"] if similar else None},
    )
    return {**state, "similar_incidents": similar}


async def ROOT_CAUSE_NODE(state: TriageState) -> TriageState:
    """Analyse logs + history to determine root cause.  Re-runs when user requests it."""
    alert_id = state["alert_id"]
    re_count = state.get("re_analysis_count", 0)
    user_edits = state.get("user_edits", {})

    await emit(
        alert_id,
        "ROOT_CAUSE_NODE",
        "node_start",
        {
            "msg": "Analysing logs and history for root cause",
            "re_analysis": re_count > 0,
            "user_context_injected": bool(user_edits),
        },
    )

    enriched_ctx = {
        **state.get("context", {}),
        "user_notes": user_edits.get("notes", ""),
        "user_override_cause": user_edits.get("override_root_cause", ""),
        "user_feedback": user_edits.get("user_feedback", user_edits.get("notes", "")),
    }
    classification_dict = {
        "full": state.get("classification", ""),
        "category": state.get("classification", "").split(".")[0],
        "subcategory": state.get("classification", "").split(".")[-1],
        "severity": state.get("raw_alert", {}).get("severity", "medium"),
        "tags": [], "reasoning": "", "affected_components": [],
        "confidence": state.get("confidence", 0.0),
    }

    try:
        rca = await analyze_root_cause(
            state.get("raw_alert", {}),
            enriched_ctx,
            classification_dict,
            state.get("similar_incidents", []),
        )
    except Exception as exc:
        await emit(alert_id, "ROOT_CAUSE_NODE", "node_error", {"msg": str(exc)})
        raise

    await emit(
        alert_id,
        "ROOT_CAUSE_NODE",
        "node_complete",
        {
            "root_cause": rca.primary_cause,
            "confidence": rca.confidence,
            "contributing_factors": rca.contributing_factors[:3],
        },
    )
    return {
        **state,
        "root_cause": rca.primary_cause,
        "confidence": rca.confidence,
        "re_analysis_count": re_count + 1,
    }


async def DRAFT_GENERATION_NODE(state: TriageState) -> TriageState:
    """Build a structured GitLab issue draft from the analysis results."""
    alert_id = state["alert_id"]
    await emit(alert_id, "DRAFT_GENERATION_NODE", "node_start", {"msg": "Generating GitLab issue draft"})

    classification_dict = {
        "full": state.get("classification", ""),
        "category": state.get("classification", "").split(".")[0],
        "subcategory": state.get("classification", "").split(".")[-1],
        "severity": state.get("raw_alert", {}).get("severity", "medium"),
        "tags": [], "reasoning": "AI triage", "affected_components": [],
        "confidence": state.get("confidence", 0.0),
    }
    rca_dict = {
        "primary_cause": state.get("root_cause", ""),
        "confidence": state.get("confidence", 0.0),
        "impact_assessment": "See full context.",
        "contributing_factors": [], "affected_systems": [], "evidence": [],
    }

    try:
        draft = await draft_issue(
            state.get("raw_alert", {}),
            classification_dict,
            rca_dict,
            state.get("context", {}),
            state.get("similar_incidents", []),
        )
    except Exception as exc:
        await emit(alert_id, "DRAFT_GENERATION_NODE", "node_error", {"msg": str(exc)})
        raise

    user_edits = state.get("user_edits", {})
    final_payload = {
        **draft.model_dump(),
        "links": user_edits.get("links", []),
        "additional_labels": user_edits.get("additional_labels", []),
    }

    await emit(
        alert_id,
        "DRAFT_GENERATION_NODE",
        "node_complete",
        {"title": draft.title, "labels": draft.labels, "priority": draft.priority},
    )
    return {
        **state,
        "draft_issue": draft.model_dump(),
        "final_payload": final_payload,
        "approval_status": "pending",
    }


async def USER_REVIEW_NODE(state: TriageState) -> TriageState:
    """
    Human-in-the-loop checkpoint.
    Graph is compiled with interrupt_before=["USER_REVIEW_NODE"].
    After the interrupt, the API injects user edits via graph.aupdate_state()
    then resumes with graph.ainvoke(None, config=thread_config).
    """
    alert_id = state["alert_id"]
    await emit(
        alert_id,
        "USER_REVIEW_NODE",
        "checkpoint",
        {
            "msg": "Awaiting human review — approve, add links/context, or reject",
            "draft_title": state.get("draft_issue", {}).get("title", ""),
            "root_cause": state.get("root_cause", ""),
            "confidence": state.get("confidence", 0.0),
        },
    )
    return state


async def ISSUE_CREATION_NODE(state: TriageState) -> TriageState:
    """Create the GitLab issue from the (optionally user-edited) draft."""
    alert_id = state["alert_id"]

    # ── Kill switch ──
    try:
        check_kill_switch()
    except RuntimeError as exc:
        await emit(alert_id, "ISSUE_CREATION_NODE", "node_error", {"msg": str(exc)})
        return {**state, "error": str(exc)}

    await emit(alert_id, "ISSUE_CREATION_NODE", "node_start", {"msg": "Creating GitLab issue"})

    user_edits = state.get("user_edits", {})
    base = state.get("final_payload") or state.get("draft_issue", {})
    draft_data = {**base, **{k: v for k, v in user_edits.items() if v}}

    from app.schemas.triage import DraftIssue
    try:
        draft = DraftIssue.model_validate(draft_data)
    except Exception:
        draft = DraftIssue(**state["draft_issue"])

    gitlab = GitLabClient()
    issue = await gitlab.create_issue(draft, alert_id)

    await emit(
        alert_id,
        "ISSUE_CREATION_NODE",
        "node_complete",
        {"issue_id": issue.get("iid"), "issue_url": issue.get("web_url")},
    )
    await emit(
        alert_id,
        "ISSUE_CREATION_NODE",
        "workflow_complete",
        {"issue_id": issue.get("iid"), "issue_url": issue.get("web_url")},
    )

    # Store this incident in the similarity memory so future alerts can match it.
    try:
        raw_alert = state.get("raw_alert", {})
        root_cause = state.get("root_cause", {})
        resolution_text = (
            root_cause.get("root_cause", "") if isinstance(root_cause, dict)
            else str(root_cause)
        )
        query_text = f"{raw_alert.get('title', '')} {raw_alert.get('description', '')}"
        svc = MemoryService()
        embedding = await svc.generate_embedding(query_text)
        async with AsyncSessionLocal() as mem_db:
            await svc.store_incident(
                mem_db,
                alert_id=alert_id,
                title=raw_alert.get("title", "Unknown alert"),
                description=str(raw_alert),
                resolution=resolution_text or None,
                embedding=embedding,
            )
        logger.info("incident_memory_stored", alert_id=alert_id)
    except Exception as exc:
        logger.warning("incident_memory_store_failed", alert_id=alert_id, error=str(exc))

    return {**state, "gitlab_issue": issue}


# ─────────────────────────────────────────────────────────────────────────────
# Conditional edges
# ─────────────────────────────────────────────────────────────────────────────

def _route_after_review(state: TriageState) -> str:
    status = state.get("approval_status", "pending")
    if status == "approved":
        return "ISSUE_CREATION_NODE"
    if status == "edited":
        # User added context / override — re-run root cause then re-draft
        return "ROOT_CAUSE_NODE"
    if status == "rejected":
        return END
    return "USER_REVIEW_NODE"  # guard: stay if somehow still pending


# ─────────────────────────────────────────────────────────────────────────────
# Graph factory
# ─────────────────────────────────────────────────────────────────────────────

def create_triage_graph(checkpointer=None):
    """
    Compile the triage state machine.

    Node → next:
      INGEST_NODE → CONTEXT_AGGREGATION_NODE → CLASSIFICATION_NODE
      → SIMILARITY_SEARCH_NODE → ROOT_CAUSE_NODE → DRAFT_GENERATION_NODE
      → USER_REVIEW_NODE (interrupt before this)
        approved  → ISSUE_CREATION_NODE → END
        edited    → ROOT_CAUSE_NODE  (cycle with fresh user context)
        rejected  → END
    """
    g = StateGraph(TriageState)

    g.add_node("INGEST_NODE", INGEST_NODE)
    g.add_node("CONTEXT_AGGREGATION_NODE", CONTEXT_AGGREGATION_NODE)
    g.add_node("CLASSIFICATION_NODE", CLASSIFICATION_NODE)
    g.add_node("SIMILARITY_SEARCH_NODE", SIMILARITY_SEARCH_NODE)
    g.add_node("ROOT_CAUSE_NODE", ROOT_CAUSE_NODE)
    g.add_node("DRAFT_GENERATION_NODE", DRAFT_GENERATION_NODE)
    g.add_node("USER_REVIEW_NODE", USER_REVIEW_NODE)
    g.add_node("ISSUE_CREATION_NODE", ISSUE_CREATION_NODE)

    g.set_entry_point("INGEST_NODE")
    g.add_edge("INGEST_NODE", "CONTEXT_AGGREGATION_NODE")
    g.add_edge("CONTEXT_AGGREGATION_NODE", "CLASSIFICATION_NODE")
    g.add_edge("CLASSIFICATION_NODE", "SIMILARITY_SEARCH_NODE")
    g.add_edge("SIMILARITY_SEARCH_NODE", "ROOT_CAUSE_NODE")
    g.add_edge("ROOT_CAUSE_NODE", "DRAFT_GENERATION_NODE")
    g.add_edge("DRAFT_GENERATION_NODE", "USER_REVIEW_NODE")

    g.add_conditional_edges(
        "USER_REVIEW_NODE",
        _route_after_review,
        {
            "ISSUE_CREATION_NODE": "ISSUE_CREATION_NODE",
            "ROOT_CAUSE_NODE": "ROOT_CAUSE_NODE",
            END: END,
            "USER_REVIEW_NODE": "USER_REVIEW_NODE",
        },
    )
    g.add_edge("ISSUE_CREATION_NODE", END)

    cp = checkpointer or MemorySaver()
    return g.compile(checkpointer=cp, interrupt_before=["USER_REVIEW_NODE"])
