"""
Shared Pydantic schemas for the context-agent framework.
"""
from __future__ import annotations
from pydantic import BaseModel, Field
from typing import Any


class Finding(BaseModel):
    """A single piece of evidence or observation from a tool call."""
    source: str                     # Tool name that produced this finding
    category: str                   # e.g. "log", "metric", "topology"
    severity: str = "info"          # info | warning | critical
    summary: str
    detail: dict[str, Any] = Field(default_factory=dict)


class AgentResult(BaseModel):
    """Output produced by one specialized context agent."""
    agent_name: str
    domain: str                     # e.g. "infrastructure", "database"
    relevant: bool                  # Did this agent find anything meaningful?
    confidence: float = Field(ge=0.0, le=1.0)
    findings: list[Finding] = Field(default_factory=list)
    summary: str = ""
    recommended_actions: list[str] = Field(default_factory=list)
    raw_context: dict[str, Any] = Field(default_factory=dict)


class AgentSelection(BaseModel):
    """Router output — which agents should run for this alert."""
    selected_agents: list[str]
    reasoning: str


class AggregatedContext(BaseModel):
    """Final context assembled from all agent results.
    Extends the existing context dict shape so downstream nodes are unaffected.
    """
    # Legacy keys (preserved for backward compatibility)
    logs: list[dict] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)
    topology: dict[str, Any] = Field(default_factory=dict)
    runbooks: list[dict] = Field(default_factory=list)
    recent_deployments: list[dict] = Field(default_factory=list)
    on_call_team: dict | None = None

    # Multi-agent enrichment
    agent_results: list[AgentResult] = Field(default_factory=list)
    agents_run: list[str] = Field(default_factory=list)
    overall_confidence: float = 0.0
    key_findings: list[str] = Field(default_factory=list)
    enrichment_summary: str = ""

    def to_dict(self) -> dict:
        data = self.model_dump()
        # Serialize nested models for JSON storage
        data["agent_results"] = [r.model_dump() for r in self.agent_results]
        return data
