from pydantic import BaseModel, Field
from typing import Any
from enum import Enum

class TriageState(BaseModel):
    """Complete state for the triage LangGraph workflow."""
    alert_id: str
    raw_alert: dict[str, Any]
    context: dict[str, Any] = {}
    classification: dict[str, Any] = {}
    similar_incidents: list[dict] = []
    root_cause: dict[str, Any] = {}
    confidence: float = 0.0
    draft_issue: dict[str, Any] = {}
    user_edits: dict[str, Any] = {}
    approval_status: str = "pending"  # pending | approved | rejected
    gitlab_issue: dict[str, Any] = {}
    error: str | None = None
    current_step: str = "init"

class Classification(BaseModel):
    category: str = Field(..., description="e.g. infrastructure, application, database, network")
    subcategory: str
    severity: str = Field(..., pattern="^(critical|high|medium|low)$")
    tags: list[str] = []
    affected_components: list[str] = []
    confidence: float = Field(..., ge=0.0, le=1.0)
    reasoning: str

class RootCauseAnalysis(BaseModel):
    primary_cause: str
    contributing_factors: list[str] = []
    affected_systems: list[str] = []
    impact_assessment: str
    confidence: float = Field(..., ge=0.0, le=1.0)
    evidence: list[str] = []

class DraftIssue(BaseModel):
    title: str
    description: str
    labels: list[str] = []
    assignees: list[str] = []
    milestone: str | None = None
    priority: str
    estimated_resolution_time: str | None = None

class TriageApproval(BaseModel):
    approval_status: str = Field(..., pattern="^(approved|rejected|edited)$")
    user_edits: dict[str, Any] = {}
    feedback: str | None = None   # User's feedback for re-analysis (used when edited)
    reviewer_notes: str | None = None
