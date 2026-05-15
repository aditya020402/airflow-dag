import uuid
from datetime import datetime
from sqlalchemy import String, DateTime, JSON, Float, Text, Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.dialects.postgresql import UUID
from app.database import Base
import enum

class AlertSource(str, enum.Enum):
    BIGPANDA = "bigpanda"
    MANUAL = "manual"
    WEBHOOK = "webhook"

class AlertStatus(str, enum.Enum):
    PENDING = "pending"
    TRIAGING = "triaging"
    TRIAGED = "triaged"
    ISSUE_CREATED = "issue_created"
    RESOLVING = "resolving"
    RESOLVED = "resolved"
    FAILED = "failed"

class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    external_id: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True)
    source: Mapped[AlertSource] = mapped_column(SAEnum(AlertSource), default=AlertSource.MANUAL)
    status: Mapped[AlertStatus] = mapped_column(SAEnum(AlertStatus), default=AlertStatus.PENDING)

    # Raw alert payload from BigPanda or manual input
    raw_payload: Mapped[dict] = mapped_column(JSON, nullable=False)

    # Parsed/enriched fields
    title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    severity: Mapped[str | None] = mapped_column(String(50), nullable=True)
    affected_service: Mapped[str | None] = mapped_column(String(255), nullable=True)
    affected_environment: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # Aggregated context from external sources
    context: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # AI analysis results
    classification: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    root_cause: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    similar_incidents: Mapped[list | None] = mapped_column(JSON, nullable=True)

    # GitLab issue
    gitlab_issue_id: Mapped[int | None] = mapped_column(nullable=True)
    gitlab_issue_url: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # Embedding for similarity search
    embedding: Mapped[list | None] = mapped_column(JSON, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
