import uuid
from datetime import datetime
from sqlalchemy import String, DateTime, JSON, Boolean, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.dialects.postgresql import UUID
from app.database import Base

class Operator(Base):
    __tablename__ = "operators"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    operator_id: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[str] = mapped_column(String(50), nullable=False, default="1.0.0")
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)

    # JSON Schema for parameters
    parameters_schema: Mapped[dict] = mapped_column(JSON, nullable=False)

    # Safety constraints
    constraints: Mapped[dict] = mapped_column(JSON, default=dict)
    safety_rules: Mapped[dict] = mapped_column(JSON, default=dict)

    # What adapter handles execution
    adapter_type: Mapped[str] = mapped_column(String(100), nullable=False)
    adapter_config: Mapped[dict] = mapped_column(JSON, default=dict)

    # Allowed environments
    allowed_environments: Mapped[list] = mapped_column(JSON, default=list)

    # Airflow operator class to compile to
    airflow_operator_class: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Python code template showing how this operator executes (editable by users)
    code_template: Mapped[str | None] = mapped_column(Text, nullable=True)

    # JSON Schema describing the structure and format of this operator's output
    output_schema: Mapped[dict] = mapped_column(JSON, default=dict)

    # Parameters that require a human to supply a value before the DAG can run.
    # human_required_params: list of parameter names (e.g. ["ip_address", "table_name"])
    # human_param_prompts: map of param_name → prompt shown to the operator in the UI
    human_required_params: Mapped[list] = mapped_column(JSON, default=list)
    human_param_prompts: Mapped[dict] = mapped_column(JSON, default=dict)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
