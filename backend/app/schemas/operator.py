from pydantic import BaseModel, Field, field_validator
import uuid
from datetime import datetime
from typing import Any


class OperatorCreate(BaseModel):
    operator_id: str = Field(..., pattern="^[a-z]+\\.[a-z_]+$", description="Format: category.action")
    version: str = "1.0.0"
    name: str
    description: str
    parameters_schema: dict
    output_schema: dict = {}
    constraints: dict = {}
    safety_rules: dict = {}
    adapter_type: str
    adapter_config: dict = {}
    allowed_environments: list[str] = []
    airflow_operator_class: str | None = None
    code_template: str | None = None
    requires_approval: bool = False
    human_required_params: list[str] = []
    human_param_prompts: dict[str, str] = {}


class OperatorUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    parameters_schema: dict | None = None
    output_schema: dict | None = None
    constraints: dict | None = None
    safety_rules: dict | None = None
    adapter_type: str | None = None
    adapter_config: dict | None = None
    allowed_environments: list[str] | None = None
    airflow_operator_class: str | None = None
    code_template: str | None = None
    is_active: bool | None = None
    requires_approval: bool | None = None
    human_required_params: list[str] | None = None
    human_param_prompts: dict[str, str] | None = None


class OperatorResponse(BaseModel):
    id: uuid.UUID
    operator_id: str
    version: str
    name: str
    description: str
    parameters_schema: dict
    output_schema: dict
    constraints: dict
    safety_rules: dict
    adapter_type: str
    adapter_config: dict
    allowed_environments: list[str]
    airflow_operator_class: str | None
    code_template: str | None
    is_active: bool
    requires_approval: bool
    human_required_params: list[str]
    human_param_prompts: dict[str, str]
    created_at: datetime

    model_config = {"from_attributes": True}

    @field_validator("human_required_params", mode="before")
    @classmethod
    def _default_hrp(cls, v: Any) -> list:
        return v if v is not None else []

    @field_validator("human_param_prompts", mode="before")
    @classmethod
    def _default_hpp(cls, v: Any) -> dict:
        return v if v is not None else {}


class OperatorRequestCreate(BaseModel):
    """Payload for submitting a new operator contribution request."""
    name: str
    operator_id: str = Field(..., pattern=r"^[a-z]+\.[a-z_]+$", description="Format: category.action")
    description: str
    justification: str = Field(..., description="Why this operator is needed")
    adapter_type: str
    airflow_operator_class: str | None = None
    allowed_environments: list[str] = ["dev", "staging", "production"]
    requires_approval: bool = False
    code_template: str | None = None
    parameters_schema: dict[str, Any] = {}
    output_schema: dict[str, Any] = {}
    safety_rules: dict[str, Any] = {}
    constraints: dict[str, Any] = {}
    human_required_params: list[str] = []
    human_param_prompts: dict[str, str] = {}


class OperatorRequestSummary(BaseModel):
    """A GitLab issue representing an operator contribution request."""
    iid: int
    title: str
    state: str          # "opened" | "closed"
    labels: list[str]
    web_url: str
    created_at: str
    author: str
    is_approved: bool
    is_rejected: bool
    is_pending: bool
