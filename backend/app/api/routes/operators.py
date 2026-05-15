"""
Operator registry API.

  GET    /operators                           — list all operators
  POST   /operators                           — register a new operator
  POST   /operators/requests                  — submit a contribution request (→ GitLab issue)
  GET    /operators/requests                  — list contribution requests from GitLab
  POST   /operators/requests/{iid}/import     — import an approved request into the local DB
  GET    /operators/{operator_id}             — get a specific operator by string id
  PUT    /operators/{operator_id}             — update an operator
"""
import uuid
import structlog
from fastapi import APIRouter, Depends, HTTPException, Request
from jose import jwt, JWTError
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db_session
from app.config import get_settings
from app.models.operator import Operator
from app.models.user import User
from app.registry.operator_registry import list_operators, create_operator, get_operator
from app.schemas.operator import (
    OperatorCreate,
    OperatorUpdate,
    OperatorResponse,
    OperatorRequestCreate,
    OperatorRequestSummary,
)
from app.services.gitlab_service import OperatorLibraryClient

router = APIRouter(prefix="/operators", tags=["operators"])
logger = structlog.get_logger()
settings = get_settings()


# ─── Operator library ─────────────────────────────────────────────────────────

@router.get("", response_model=list[OperatorResponse])
async def get_operators(db: AsyncSession = Depends(get_db_session)):
    return await list_operators(db, active_only=False)


@router.post("", response_model=OperatorResponse, status_code=201)
async def register_operator(
    payload: OperatorCreate,
    db: AsyncSession = Depends(get_db_session),
):
    existing = await get_operator(db, payload.operator_id, payload.version)
    if existing:
        raise HTTPException(status_code=409, detail="Operator already exists with this version")
    return await create_operator(db, payload)


# ─── Contribution requests — MUST be before /{operator_id} ───────────────────

@router.post("/requests", status_code=201)
async def submit_operator_request(
    payload: OperatorRequestCreate,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
):
    """Create a GitLab issue in the operator library project for review."""
    if not settings.gitlab_operator_library_project_id:
        raise HTTPException(
            status_code=503,
            detail="Operator library project not configured (GITLAB_OPERATOR_LIBRARY_PROJECT_ID)",
        )

    # Identify requester from Bearer token (best-effort — never blocks the request)
    requester = "Anonymous"
    auth = request.headers.get("Authorization", "")
    token = auth.removeprefix("Bearer ").strip()
    if token:
        try:
            decoded = jwt.decode(token, settings.secret_key, algorithms=["HS256"])
            result = await db.execute(select(User).where(User.id == uuid.UUID(decoded["sub"])))
            user = result.scalar_one_or_none()
            if user:
                requester = f"{user.display_name} (@{user.username} on GitHub)"
        except (JWTError, Exception):
            pass

    operator_data = {
        "operator_id": payload.operator_id,
        "version": "1.0.0",
        "name": payload.name,
        "description": payload.description,
        "justification": payload.justification,
        "adapter_type": payload.adapter_type,
        "airflow_operator_class": payload.airflow_operator_class,
        "allowed_environments": payload.allowed_environments,
        "requires_approval": payload.requires_approval,
        "code_template": payload.code_template,
        "parameters_schema": payload.parameters_schema,
        "output_schema": payload.output_schema,
        "safety_rules": payload.safety_rules,
        "constraints": payload.constraints,
        "adapter_config": {},
        "human_required_params": payload.human_required_params,
        "human_param_prompts": payload.human_param_prompts,
    }

    client = OperatorLibraryClient()
    issue = await client.create_request_issue(
        operator_data=operator_data,
        requester=requester,
        justification=payload.justification,
    )

    return {
        "iid": issue["iid"],
        "web_url": issue["web_url"],
        "title": issue["title"],
    }


@router.get("/requests", response_model=list[OperatorRequestSummary])
async def list_operator_requests():
    """Proxy operator contribution requests from the GitLab operator library."""
    if not settings.gitlab_operator_library_project_id:
        return []

    client = OperatorLibraryClient()
    issues = await client.list_requests()

    return [
        OperatorRequestSummary(
            iid=issue["iid"],
            title=issue["title"].removeprefix("[Operator Request] "),
            state=issue["state"],
            labels=issue.get("labels", []),
            web_url=issue["web_url"],
            created_at=issue["created_at"],
            author=issue.get("author", {}).get("name", "Unknown"),
            is_approved="approved" in issue.get("labels", []),
            is_rejected="rejected" in issue.get("labels", []),
            is_pending=issue["state"] == "opened",
        )
        for issue in issues
    ]


@router.get("/requests/{iid}")
async def get_operator_request(iid: int):
    """Return the parsed operator data for a specific contribution request (for pre-filling the edit form)."""
    if not settings.gitlab_operator_library_project_id:
        raise HTTPException(status_code=503, detail="Operator library project not configured")

    client = OperatorLibraryClient()
    issue = await client.get_request(iid)

    try:
        op_data = client.parse_operator_data(issue.get("description", ""))
    except (ValueError, Exception) as exc:
        raise HTTPException(status_code=422, detail=f"Could not parse operator data: {exc}")

    return op_data


@router.post("/requests/{iid}/resubmit")
async def resubmit_operator_request(
    iid: int,
    payload: OperatorRequestCreate,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
):
    """Update a rejected GitLab issue in-place: new data, reopen, reset to pending-review."""
    if not settings.gitlab_operator_library_project_id:
        raise HTTPException(status_code=503, detail="Operator library project not configured")

    # Verify the issue exists and is actually rejected before allowing resubmit
    client = OperatorLibraryClient()
    issue = await client.get_request(iid)
    labels = issue.get("labels", [])
    if "rejected" not in labels:
        raise HTTPException(status_code=400, detail="Only rejected requests can be resubmitted")

    # Identify requester (same as submit)
    requester = "Anonymous"
    auth = request.headers.get("Authorization", "")
    token = auth.removeprefix("Bearer ").strip()
    if token:
        try:
            decoded = jwt.decode(token, settings.secret_key, algorithms=["HS256"])
            result = await db.execute(select(User).where(User.id == uuid.UUID(decoded["sub"])))
            user = result.scalar_one_or_none()
            if user:
                requester = f"{user.display_name} (@{user.username} on GitHub)"
        except (JWTError, Exception):
            pass

    operator_data = {
        "operator_id": payload.operator_id,
        "version": "1.0.0",
        "name": payload.name,
        "description": payload.description,
        "justification": payload.justification,
        "adapter_type": payload.adapter_type,
        "airflow_operator_class": payload.airflow_operator_class,
        "allowed_environments": payload.allowed_environments,
        "requires_approval": payload.requires_approval,
        "code_template": payload.code_template,
        "parameters_schema": payload.parameters_schema,
        "output_schema": payload.output_schema,
        "safety_rules": payload.safety_rules,
        "constraints": payload.constraints,
        "adapter_config": {},
        "human_required_params": payload.human_required_params,
        "human_param_prompts": payload.human_param_prompts,
    }

    updated = await client.update_request_issue(
        iid=iid,
        operator_data=operator_data,
        requester=requester,
        justification=payload.justification,
    )

    logger.info("operator_request_resubmitted", iid=iid, operator_id=payload.operator_id)
    return {
        "iid": updated["iid"],
        "web_url": updated["web_url"],
        "title": updated["title"],
    }


@router.post("/requests/{iid}/import", response_model=OperatorResponse, status_code=201)
async def import_operator_from_request(
    iid: int,
    db: AsyncSession = Depends(get_db_session),
):
    """Parse an approved GitLab operator request and add it to the local operator library."""
    if not settings.gitlab_operator_library_project_id:
        raise HTTPException(status_code=503, detail="Operator library project not configured")

    client = OperatorLibraryClient()
    issue = await client.get_request(iid)

    labels = issue.get("labels", [])
    if "approved" not in labels:
        raise HTTPException(status_code=400, detail="This request has not been approved yet")

    try:
        op_data = client.parse_operator_data(issue.get("description", ""))
    except (ValueError, Exception) as exc:
        logger.error("operator_import_parse_error", iid=iid, error=str(exc))
        raise HTTPException(status_code=422, detail=f"Could not parse operator data: {exc}")

    # Prevent duplicate imports
    existing = await get_operator(db, op_data["operator_id"], op_data.get("version", "1.0.0"))
    if existing:
        raise HTTPException(
            status_code=409,
            detail=f"Operator '{op_data['operator_id']}' already exists in the library",
        )

    create_payload = OperatorCreate(
        operator_id=op_data["operator_id"],
        version=op_data.get("version", "1.0.0"),
        name=op_data["name"],
        description=op_data["description"],
        adapter_type=op_data["adapter_type"],
        airflow_operator_class=op_data.get("airflow_operator_class"),
        allowed_environments=op_data.get("allowed_environments", []),
        requires_approval=op_data.get("requires_approval", False),
        code_template=op_data.get("code_template"),
        parameters_schema=op_data.get("parameters_schema", {}),
        safety_rules=op_data.get("safety_rules", {}),
        constraints=op_data.get("constraints", {}),
        adapter_config=op_data.get("adapter_config", {}),
        human_required_params=op_data.get("human_required_params", []),
        human_param_prompts=op_data.get("human_param_prompts", {}),
    )
    op = await create_operator(db, create_payload)
    logger.info("operator_imported_from_request", iid=iid, operator_id=op.operator_id)
    return op


# ─── Single operator (parameterised — must stay after literal routes) ─────────

@router.get("/{operator_id}", response_model=OperatorResponse)
async def get_single_operator(
    operator_id: str,
    version: str = "1.0.0",
    db: AsyncSession = Depends(get_db_session),
):
    result = await db.execute(
        select(Operator).where(
            and_(Operator.operator_id == operator_id, Operator.version == version)
        )
    )
    op = result.scalar_one_or_none()
    if not op:
        raise HTTPException(status_code=404)
    return op


@router.put("/{operator_id}", response_model=OperatorResponse)
async def update_operator(
    operator_id: str,
    payload: OperatorUpdate,
    version: str = "1.0.0",
    db: AsyncSession = Depends(get_db_session),
):
    result = await db.execute(
        select(Operator).where(
            and_(Operator.operator_id == operator_id, Operator.version == version)
        )
    )
    op = result.scalar_one_or_none()
    if not op:
        raise HTTPException(status_code=404)

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(op, field, value)

    await db.commit()
    await db.refresh(op)
    return op
