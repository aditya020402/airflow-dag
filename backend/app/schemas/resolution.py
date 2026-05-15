from pydantic import BaseModel, Field
from typing import Any
from enum import Enum

class ResolutionState(BaseModel):
    """Complete state for the resolution LangGraph workflow."""
    issue_id: str
    issue_data: dict[str, Any] = {}
    plan: dict[str, Any] = {}
    generated_config: dict[str, Any] = {}
    validation_errors: list[str] = []
    execution_logs: list[dict] = []
    retry_count: int = 0
    execution_status: str = "pending"
    pipeline_id: int | None = None
    dag_id: str | None = None
    error: str | None = None
    current_step: str = "init"
    fix_suggestions: list[str] = []

class ResolutionStep(BaseModel):
    step_id: str
    operator_id: str
    operator_version: str = "1.0.0"
    description: str
    parameters: dict[str, Any]
    depends_on: list[str] = []
    timeout_seconds: int = 300
    retry_count: int = 0
    on_failure: str = "fail"  # fail | continue | retry

class ResolutionPlan(BaseModel):
    plan_id: str
    issue_id: str
    description: str
    steps: list[ResolutionStep]
    estimated_duration_seconds: int
    risk_level: str = Field(..., pattern="^(low|medium|high)$")
    rollback_plan: str | None = None
    requires_approval: bool = False
    rationale: str = ""          # Why this plan was chosen; which pattern it follows
    pattern_used: str | None = None  # pattern_id from the pattern store, if any

class DAGConfig(BaseModel):
    """JSON config that AI generates — backend compiles this to Airflow DAG."""
    dag_id: str
    description: str
    schedule: str | None = None
    tags: list[str] = []
    steps: list[ResolutionStep]
    max_active_runs: int = 1
    catchup: bool = False
    operator_whitelist: list[str] = []
    rationale: str = ""          # LLM explanation of operator choices and config decisions

class ValidationResult(BaseModel):
    passed: bool
    errors: list[str] = []
    warnings: list[str] = []
    fixed_issues: list[str] = []
