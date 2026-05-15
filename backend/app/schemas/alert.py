from pydantic import BaseModel, Field
from typing import Any
from enum import Enum
import uuid
from datetime import datetime

class AlertSource(str, Enum):
    BIGPANDA = "bigpanda"
    MANUAL = "manual"
    WEBHOOK = "webhook"

class BigPandaAlert(BaseModel):
    """Schema matching BigPanda alert webhook payload."""
    id: str
    status: str
    started_at: int
    ended_at: int | None = None
    active_patches: list[dict] = []
    incidents: list[dict] = []
    tags: dict[str, Any] = {}

    # Key fields we extract
    host: str | None = None
    service: str | None = None
    check: str | None = None
    description: str | None = None
    cluster: str | None = None
    environment: str | None = None

class ManualAlertInput(BaseModel):
    """Manual alert input from UI."""
    title: str = Field(..., min_length=5, max_length=500)
    description: str = Field(..., min_length=10)
    severity: str = Field(default="medium", pattern="^(critical|high|medium|low)$")
    affected_service: str | None = None
    affected_environment: str | None = None
    additional_context: str | None = None  # Articles, runbook links, extra observations
    raw_payload: dict[str, Any] = {}

class AlertResponse(BaseModel):
    id: uuid.UUID
    external_id: str | None
    source: AlertSource
    status: str
    title: str | None
    severity: str | None
    affected_service: str | None
    affected_environment: str | None
    classification: dict | None
    root_cause: dict | None
    confidence: float | None
    gitlab_issue_id: int | None
    gitlab_issue_url: str | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}

class AlertListResponse(BaseModel):
    items: list[AlertResponse]
    total: int
    page: int
    page_size: int
