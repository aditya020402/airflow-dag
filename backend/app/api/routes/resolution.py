"""
Resolution workflow API.

  POST /resolution/trigger/{issue_id}        — queue a resolution job; returns execution_id
  POST /resolution/{execution_id}/approve    — human approves Phase 1; runs Phase 2 in background
  GET  /resolution/{execution_id}/status     — poll execution progress
  GET  /resolution/alert/{alert_id}          — list all executions for an alert (newest first)
"""
import uuid
import structlog
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update

from app.api.deps import get_db_session, get_current_user
from app.models.execution import Execution, ExecutionStatus
from app.models.alert import Alert, AlertStatus
from app.models.job import JobType
from app.models.user import User
from app.services.job_service import create_job
from app.workflows.events import emit

router = APIRouter(prefix="/resolution", tags=["resolution"])
logger = structlog.get_logger()


# ─────────────────────────────────────────────────────────────────────────────
# Trigger — creates Execution record upfront so caller can poll by ID
# ─────────────────────────────────────────────────────────────────────────────

@router.post("/trigger/{issue_id}", status_code=202)
async def trigger_resolution(
    issue_id: str,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
):
    """Queue a resolution workflow job for a GitLab issue."""
    # Resolve alert_id from gitlab_issue_id so executions can be listed by alert
    alert_obj = None
    if str(issue_id).isdigit():
        a_result = await db.execute(
            select(Alert).where(Alert.gitlab_issue_id == int(issue_id))
        )
        alert_obj = a_result.scalar_one_or_none()

    # Create Execution record now so the frontend has an ID to poll
    execution = Execution(
        gitlab_issue_id=int(issue_id) if str(issue_id).isdigit() else None,
        alert_id=alert_obj.id if alert_obj else None,
        triggered_by=current_user.id,
        status=ExecutionStatus.PENDING,
    )
    db.add(execution)
    await db.commit()
    await db.refresh(execution)
    execution_id = str(execution.id)

    # Pass execution_id in job payload so worker updates the same record
    job = await create_job(
        db,
        JobType.RESOLUTION,
        {"issue_id": issue_id, "execution_id": execution_id},
        issue_id=issue_id,
    )
    return {
        "job_id": str(job.id),
        "execution_id": execution_id,
        "issue_id": issue_id,
        "status": "queued",
    }


# ─────────────────────────────────────────────────────────────────────────────
# Approval — Phase 2 runs EXECUTION_NODE → LOG_ANALYZER_NODE → UPDATE_ISSUE_NODE
# ─────────────────────────────────────────────────────────────────────────────

@router.post("/{execution_id}/approve", status_code=202)
async def approve_resolution(
    execution_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
):
    """Human approves the compiled DAG; triggers Phase 2 execution in background."""
    result = await db.execute(select(Execution).where(Execution.id == execution_id))
    execution = result.scalar_one_or_none()
    if not execution:
        raise HTTPException(status_code=404, detail="Execution not found")
    if execution.triggered_by != current_user.id:
        raise HTTPException(status_code=403, detail="Not your execution")

    if execution.status != ExecutionStatus.VALIDATING:
        raise HTTPException(
            status_code=400,
            detail=f"Execution is not ready for approval (status={execution.status}). "
                   "Phase 1 must complete before you can approve.",
        )

    execution.status = ExecutionStatus.RUNNING
    await db.commit()

    # Emit session_reset so the frontend WebSocket doesn't treat the previous
    # run's ESCALATE_NODE as a terminal event for this new Phase 2 execution.
    alert_id_str: str | None = str(execution.alert_id) if execution.alert_id else None
    room = alert_id_str or f"issue-{execution.gitlab_issue_id}"
    await emit(room, "WORKFLOW", "session_reset", {"execution_id": str(execution_id), "phase": 2})

    background_tasks.add_task(_run_resolution_phase2, str(execution_id))
    return {"status": "approved", "execution_id": str(execution_id)}


# ─────────────────────────────────────────────────────────────────────────────
# List executions for an alert (run history)
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/alert/{alert_id}")
async def list_alert_executions(
    alert_id: uuid.UUID,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
):
    """Return the current user's executions for an alert, newest first."""
    result = await db.execute(
        select(Execution)
        .where(Execution.alert_id == alert_id)
        .where(Execution.triggered_by == current_user.id)
        .order_by(Execution.created_at.desc())
    )
    executions = result.scalars().all()
    return [
        {
            "execution_id": str(e.id),
            "status": e.status,
            "pipeline_id": e.gitlab_pipeline_id,
            "branch_name": e.branch_name,
            "mr_url": e.gitlab_mr_url,
            "mr_iid": e.gitlab_mr_iid,
            "retry_count": e.retry_count,
            "created_at": e.created_at.isoformat() if e.created_at else None,
        }
        for e in executions
    ]


# ─────────────────────────────────────────────────────────────────────────────
# Status polling
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/{execution_id}/status")
async def get_execution_status(
    execution_id: uuid.UUID,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Execution).where(Execution.id == execution_id))
    execution = result.scalar_one_or_none()
    if not execution:
        raise HTTPException(status_code=404)
    if execution.triggered_by != current_user.id:
        raise HTTPException(status_code=403, detail="Not your execution")

    return {
        "execution_id": str(execution.id),
        "status": execution.status,
        "pipeline_id": execution.gitlab_pipeline_id,
        "airflow_dag_id": execution.airflow_dag_id,
        "airflow_dag_run_id": execution.airflow_dag_run_id,
        "validation_errors": execution.validation_errors or [],
        "execution_logs": execution.execution_logs if isinstance(execution.execution_logs, list) else [],
        "retry_count": execution.retry_count,
        "branch_name": execution.branch_name,
        "mr_url": execution.gitlab_mr_url,
        "mr_iid": execution.gitlab_mr_iid,
        "human_inputs_needed": execution.human_inputs_needed or [],
        "dag_config": execution.dag_config or {},
    }


# ─────────────────────────────────────────────────────────────────────────────
# DAG config update — user edits the AI-generated config via the DAG editor
# ─────────────────────────────────────────────────────────────────────────────

class DagConfigUpdatePayload(BaseModel):
    dag_config: dict


@router.patch("/{execution_id}/config", status_code=202)
async def update_dag_config(
    execution_id: uuid.UUID,
    payload: DagConfigUpdatePayload,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
):
    """
    Replace the AI-generated dag_config with the user's edited version,
    then re-run COMPILER_NODE → VALIDATOR_NODE (same path as input resume).
    Can be called from the DAG editor before the approval gate.
    """
    result = await db.execute(select(Execution).where(Execution.id == execution_id))
    execution = result.scalar_one_or_none()
    if not execution:
        raise HTTPException(status_code=404, detail="Execution not found")
    if execution.triggered_by != current_user.id:
        raise HTTPException(status_code=403, detail="Not your execution")

    allowed_statuses = {ExecutionStatus.PENDING, ExecutionStatus.VALIDATING, ExecutionStatus.AWAITING_INPUT}
    if execution.status not in allowed_statuses:
        raise HTTPException(
            status_code=400,
            detail=f"Config can only be edited before execution starts (status={execution.status})",
        )

    execution.dag_config = payload.dag_config
    execution.status = ExecutionStatus.PENDING
    execution.compiled_dag = None
    execution.validation_errors = []
    execution.human_inputs_needed = None
    await db.commit()

    alert_id_str = str(execution.alert_id) if execution.alert_id else None
    await create_job(
        db,
        JobType.RESOLUTION_INPUT_RESUME,
        {"execution_id": str(execution_id)},
        alert_id=alert_id_str,
        issue_id=str(execution.gitlab_issue_id or ""),
    )
    await db.commit()

    logger.info("dag_config_updated_by_user", execution_id=str(execution_id))
    return {"status": "recompiling", "execution_id": str(execution_id)}


# ─────────────────────────────────────────────────────────────────────────────
# Human inputs — submit values for operators that require them
# ─────────────────────────────────────────────────────────────────────────────

class UserInputsPayload(BaseModel):
    # Keyed as "step_id.param_name" → value
    inputs: dict[str, str]


@router.post("/{execution_id}/user-inputs", status_code=202)
async def submit_user_inputs(
    execution_id: uuid.UUID,
    payload: UserInputsPayload,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
):
    """
    Receive human-supplied parameter values for operators that require them.
    Merges the values into the dag_config, clears human_inputs_needed,
    and enqueues a RESOLUTION_INPUT_RESUME job to continue compilation.
    """
    result = await db.execute(select(Execution).where(Execution.id == execution_id))
    execution = result.scalar_one_or_none()
    if not execution:
        raise HTTPException(status_code=404, detail="Execution not found")
    if execution.triggered_by != current_user.id:
        raise HTTPException(status_code=403, detail="Not your execution")
    if execution.status != ExecutionStatus.AWAITING_INPUT:
        raise HTTPException(
            status_code=400,
            detail=f"Execution is not awaiting input (status={execution.status})",
        )

    # Merge user inputs into dag_config.steps[step_id].parameters
    dag_config = dict(execution.dag_config or {})
    steps = list(dag_config.get("steps", []))

    for dot_key, value in payload.inputs.items():
        # dot_key is "step_id.param_name"
        if "." not in dot_key:
            continue
        step_id, param_name = dot_key.split(".", 1)
        for step in steps:
            sid = step.get("step_id") or step.get("id", "")
            if sid == step_id:
                params = step.setdefault("parameters", {})
                params[param_name] = value
                break

    dag_config["steps"] = steps
    execution.dag_config = dag_config
    execution.status = ExecutionStatus.PENDING
    execution.human_inputs_needed = None
    await db.commit()

    # Queue a resume job so the worker continues from COMPILER_NODE
    alert_id_str = str(execution.alert_id) if execution.alert_id else None
    await create_job(
        db,
        JobType.RESOLUTION_INPUT_RESUME,
        {"execution_id": str(execution_id)},
        alert_id=alert_id_str,
        issue_id=str(execution.gitlab_issue_id or ""),
    )

    return {"status": "inputs_received", "execution_id": str(execution_id)}


# ─────────────────────────────────────────────────────────────────────────────
# Phase 2 background task
# ─────────────────────────────────────────────────────────────────────────────

async def _run_resolution_phase2(execution_id: str) -> None:
    """
    Run Phase 2 resolution nodes directly using state reconstructed from Execution record.

    Loop (up to 3 attempts):
      EXECUTION_NODE → GITLAB_PIPELINE_NODE
        CI success → AIRFLOW_DEPLOY_NODE → AIRFLOW_MONITOR_NODE
          Airflow success → UPDATE_ISSUE_NODE → done
          Airflow fail    → FIX_NODE → COMPILER_NODE → VALIDATOR_NODE → next attempt
        CI fail → FIX_NODE → COMPILER_NODE → VALIDATOR_NODE → next attempt
      Exhausted → ESCALATE_NODE
    """
    from app.database import AsyncSessionLocal
    from app.workflows.resolution import (
        EXECUTION_NODE,
        GITLAB_PIPELINE_NODE,
        AIRFLOW_DEPLOY_NODE,
        AIRFLOW_MONITOR_NODE,
        UPDATE_ISSUE_NODE,
        ESCALATE_NODE,
        COMPILER_NODE,
        VALIDATOR_NODE,
        FIX_NODE,
        _route_after_gitlab_pipeline,
        _route_after_airflow_monitor,
    )

    # Load execution state in a short-lived session, then close it.
    # Keeping the session open during the 20–30 min pipeline/Airflow polls
    # would risk connection timeouts.
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(Execution).where(Execution.id == uuid.UUID(execution_id))
        )
        execution = result.scalar_one_or_none()
        if not execution:
            logger.warning("phase2_execution_not_found", execution_id=execution_id)
            return

        alert_id: str | None = None
        if execution.alert_id:
            alert_id = str(execution.alert_id)
        elif execution.gitlab_issue_id:
            a_result = await db.execute(
                select(Alert).where(Alert.gitlab_issue_id == execution.gitlab_issue_id)
            )
            alert = a_result.scalar_one_or_none()
            if alert:
                alert_id = str(alert.id)

        issue_id = str(execution.gitlab_issue_id or "")
        room = alert_id or f"issue-{issue_id}"

        state: dict = {
            "issue_id": issue_id,
            "alert_id": alert_id,
            "issue_data": {},
            "plan": execution.resolution_plan or {},
            "generated_config": execution.dag_config or {},
            "dag_code": execution.compiled_dag or "",
            "yaml_plan": execution.compiled_dag or "",  # compiled_dag now stores YAML
            "validation_errors": execution.validation_errors or [],
            "execution_logs": "",
            "execution_status": "pending",
            "pipeline_id": None,
            "push_timestamp": None,
            "gitlab_pipeline_status": None,
            "airflow_dag_run_id": None,
            "airflow_run_status": None,
            "approval_status": "approved",
            "retry_count": execution.retry_count or 0,
            "fix_history": [],
            "escalated": False,
            "branch_name": execution.branch_name or None,
            "mr_url": execution.gitlab_mr_url or None,
            "mr_iid": execution.gitlab_mr_iid or None,
        }
    # session closed — safe to run long-running workflow

    if not state.get("dag_code"):
        logger.error(
            "phase2_missing_dag_code",
            execution_id=execution_id,
            detail="compiled_dag is empty — Phase 1 did not complete before approval",
        )
        async with AsyncSessionLocal() as _db:
            await _db.execute(
                update(Execution)
                .where(Execution.id == uuid.UUID(execution_id))
                .values(status=ExecutionStatus.FAILED)
            )
            await _db.commit()
        return

    MAX_RETRIES = 3
    final_status = ExecutionStatus.FAILED

    async def _write_status(status: ExecutionStatus, **extra) -> None:
        async with AsyncSessionLocal() as _db:
            await _db.execute(
                update(Execution)
                .where(Execution.id == uuid.UUID(execution_id))
                .values(status=status, **extra)
            )
            await _db.commit()

    try:
        for attempt in range(MAX_RETRIES):
            # ── Push to GitLab, wait for pipeline to start ────────────────────
            state = await EXECUTION_NODE(state)
            if state.get("pipeline_id"):
                await _write_status(
                    ExecutionStatus.RUNNING,
                    gitlab_pipeline_id=state["pipeline_id"],
                    branch_name=state.get("branch_name"),
                    gitlab_mr_url=state.get("mr_url"),
                    gitlab_mr_iid=state.get("mr_iid"),
                )

            # ── Poll GitLab CI pipeline ────────────────────────────────────────
            state = await GITLAB_PIPELINE_NODE(state)
            ci_route = _route_after_gitlab_pipeline(state)

            if ci_route == "ESCALATE_NODE":
                await _write_status(ExecutionStatus.FAILED)
                state = await ESCALATE_NODE(state)
                final_status = ExecutionStatus.FAILED
                break

            if ci_route == "AIRFLOW_DEPLOY_NODE":
                # ── Deploy to Airflow + monitor ───────────────────────────────
                state = await AIRFLOW_DEPLOY_NODE(state)
                if state.get("airflow_dag_run_id"):
                    await _write_status(
                        ExecutionStatus.RUNNING,
                        airflow_dag_id=state.get("generated_config", {}).get("dag_id"),
                        airflow_dag_run_id=state["airflow_dag_run_id"],
                    )

                state = await AIRFLOW_MONITOR_NODE(state)
                airflow_route = _route_after_airflow_monitor(state)

                if airflow_route == "UPDATE_ISSUE_NODE":
                    final_status = ExecutionStatus.SUCCESS
                    await _write_status(ExecutionStatus.SUCCESS)
                    state = await UPDATE_ISSUE_NODE(state)
                    break

                if airflow_route == "ESCALATE_NODE":
                    await _write_status(ExecutionStatus.FAILED)
                    state = await ESCALATE_NODE(state)
                    final_status = ExecutionStatus.FAILED
                    break

                # airflow_route == "FIX_NODE" — fall through to fix loop below

            # ── Fix loop: repair DAG and retry ────────────────────────────────
            retry_count = state.get("retry_count", 0)
            if retry_count >= MAX_RETRIES - 1:
                await _write_status(ExecutionStatus.FAILED)
                state = await ESCALATE_NODE(state)
                final_status = ExecutionStatus.FAILED
                break

            failure_reason = state.get("error") or "Pipeline/Airflow execution failed"
            state = {**state, "validation_errors": [failure_reason]}

            state = await FIX_NODE(state)
            state = await COMPILER_NODE(state)
            state = await VALIDATOR_NODE(state)

            if state.get("validation_errors"):
                await _write_status(ExecutionStatus.FAILED)
                state = await ESCALATE_NODE(state)
                final_status = ExecutionStatus.FAILED
                break

            # Increment retry_count so the fix-loop early-exit and routing functions
            # see the correct attempt number on the next iteration.
            state = {**state, "retry_count": retry_count + 1}
        else:
            await _write_status(ExecutionStatus.FAILED)
            state = await ESCALATE_NODE(state)
            final_status = ExecutionStatus.FAILED

    except Exception as exc:
        import httpx as _httpx
        detail = str(exc)
        if isinstance(exc, _httpx.HTTPStatusError):
            url = str(exc.response.url)
            source = "Airflow" if "airflow" in url.lower() or "/api/v2/" in url else "GitLab"
            try:
                detail = f"{source} {exc.response.status_code}: {exc.response.json()}"
            except Exception:
                detail = f"{source} {exc.response.status_code}: {exc.response.text[:300]}"
        logger.error("resolution_phase2_error", execution_id=execution_id, error=detail)
        final_status = ExecutionStatus.FAILED
        state["execution_status"] = "failed"
        # Best-effort WebSocket notification — don't let emit failures mask the real error.
        try:
            await emit(room, "ESCALATE_NODE", "node_error", {"msg": detail})
            await emit(room, "ESCALATE_NODE", "workflow_complete", {"status": "failed"})
        except Exception:
            pass

    finally:
        # Always write the terminal status even if the exception handler itself threw.
        # This is the single guaranteed path that prevents executions from being
        # stuck in RUNNING after a crash or server restart recovery.
        try:
            async with AsyncSessionLocal() as db:
                await db.execute(
                    update(Execution)
                    .where(Execution.id == uuid.UUID(execution_id))
                    .values(
                        status=final_status,
                        alert_id=uuid.UUID(alert_id) if alert_id else None,
                        gitlab_pipeline_id=state.get("pipeline_id"),
                        airflow_dag_id=state.get("generated_config", {}).get("dag_id"),
                        airflow_dag_run_id=state.get("airflow_dag_run_id"),
                        retry_count=state.get("retry_count", 0),
                        execution_logs=state.get("execution_logs"),
                        branch_name=state.get("branch_name"),
                        gitlab_mr_url=state.get("mr_url"),
                        gitlab_mr_iid=state.get("mr_iid"),
                    )
                )
                if alert_id:
                    new_alert_status = (
                        AlertStatus.RESOLVED if final_status == ExecutionStatus.SUCCESS
                        else AlertStatus.FAILED
                    )
                    await db.execute(
                        update(Alert)
                        .where(Alert.id == uuid.UUID(alert_id))
                        .values(status=new_alert_status)
                    )
                await db.commit()
        except Exception as write_exc:
            logger.error("resolution_phase2_final_write_failed",
                         execution_id=execution_id, error=str(write_exc))

    logger.info("resolution_phase2_complete", execution_id=execution_id, status=final_status)
