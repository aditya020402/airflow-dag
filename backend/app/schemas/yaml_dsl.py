"""
Pydantic models for the YAML DSL resolution plan.

These mirror the YAML structure exactly so the validation engine
can parse, validate, and report errors in a structured way.
"""
from __future__ import annotations

from typing import Any
from pydantic import BaseModel, Field, model_validator


class YAMLStep(BaseModel):
    """One step inside a YAML resolution plan."""

    id: str = Field(..., description="Unique step identifier")
    operator: str = Field(..., description="operator_id from OPERATOR_REGISTRY")
    params: dict[str, Any] = Field(..., description="Operator parameters")
    timeout: int = Field(default=300, ge=1, le=86400, description="Timeout in seconds")
    retry: int = Field(default=1, ge=0, le=5, description="Max retry attempts")
    depends_on: list[str] = Field(default_factory=list, description="Step IDs this step depends on")

    model_config = {"extra": "forbid"}   # strict — no unknown fields


class YAMLPlan(BaseModel):
    """Root YAML resolution plan."""

    id: str = Field(..., description="Unique plan ID (matches dag_id)")
    version: int = Field(..., description="Schema version — must be 1")
    alert_id: str | None = Field(default=None, description="Source alert UUID")
    steps: list[YAMLStep] = Field(..., min_length=1, description="Ordered list of resolution steps")

    model_config = {"extra": "forbid"}   # strict — no unknown fields at root level

    @model_validator(mode="after")
    def validate_dependency_references(self) -> "YAMLPlan":
        step_ids = {s.id for s in self.steps}
        for step in self.steps:
            for dep in step.depends_on:
                if dep not in step_ids:
                    raise ValueError(
                        f"Step '{step.id}' depends_on unknown step '{dep}'"
                    )
        return self

    @model_validator(mode="after")
    def validate_no_duplicate_ids(self) -> "YAMLPlan":
        seen: set[str] = set()
        for step in self.steps:
            if step.id in seen:
                raise ValueError(f"Duplicate step id: '{step.id}'")
            seen.add(step.id)
        return self


class YAMLValidationResult(BaseModel):
    passed: bool
    errors: list[str] = []
    warnings: list[str] = []
    plan: YAMLPlan | None = None
