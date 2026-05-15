"""
Resolution processor: runs Phase 1 of the resolution LangGraph workflow.

Phase 1 (automated):
  ISSUE_FETCH_NODE → PLANNER_NODE → GENERATOR_NODE → [USER_INPUT_CHECK]
  → COMPILER_NODE → VALIDATOR_NODE → (valid) → [graph pauses BEFORE APPROVAL_NODE]

After Phase 1:
  a) If human-required params are missing from any step:
     - Emits a user_input_required event listing the prompts
     - Marks Execution as AWAITING_INPUT and stores the needed inputs in human_inputs_needed
     - A separate RESOLUTION_INPUT_RESUME job continues once the user submits inputs.

  b) Otherwise (no human input needed):
     - Emits the APPROVAL_NODE checkpoint event so the frontend shows the gate
     - Saves Phase 1 state (dag_config, compiled_dag, plan) to the Execution record
     - Marks Execution as VALIDATING (awaiting human approval)

Phase 2 runs in the API process after `POST /resolution/{execution_id}/approve`.
"""
import uuid
import structlog
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update

from app.models.job import Job, JobType
from app.models.alert import Alert, AlertStatus
from app.models.execution import Execution, ExecutionStatus
from app.models.user import User  # noqa: F401 — required for FK resolution on Execution.triggered_by
from app.workflows.resolution import create_resolution_graph, COMPILER_NODE, VALIDATOR_NODE
from app.workflows.events import emit
from worker.processors.base_processor import BaseProcessor
from worker.config import get_settings

logger = structlog.get_logger()
settings = get_settings()


async def _collect_human_inputs_needed(generated_config: dict, db: AsyncSession) -> list[dict]:
    """
    Inspect each step in the generated config and return a list of missing human-required params.

    Checks both:
    1. Hardcoded Python operators in OPERATOR_REGISTRY (shared.operators.registry)
    2. DB-stored operators (operators table) with human_required_params set

    Returns a list of dicts: {step_id, operator_id, param, prompt}
    """
    # Build a map of operator_id → (human_required_params, human_param_prompts) from the DB
    db_human_params: dict[str, tuple[list, dict]] = {}
    try:
        from app.models.operator import Operator as OperatorModel
        result = await db.execute(select(OperatorModel))
        for op in result.scalars().all():
            hrp = op.human_required_params or []
            hpp = op.human_param_prompts or {}
            if hrp:
                db_human_params[op.operator_id] = (hrp, hpp)
    except Exception as exc:
        logger.warning("Could not load DB operators for human input check", error=str(exc))

    # Also load hardcoded Python registry
    py_registry: dict = {}
    try:
        from shared.operators.registry import OPERATOR_REGISTRY
        py_registry = OPERATOR_REGISTRY
    except ImportError:
        logger.warning("Could not import OPERATOR_REGISTRY — skipping hardcoded operator check")

    missing: list[dict] = []
    steps = generated_config.get("steps", [])
    for step in steps:
        step_id = step.get("step_id") or step.get("id", "?")
        operator_id = step.get("operator_id") or step.get("operator", "")
        params = step.get("parameters") or step.get("params") or {}

        # Check DB operators first, then fall back to Python registry
        if operator_id in db_human_params:
            hrp, hpp = db_human_params[operator_id]
        elif operator_id in py_registry:
            op_cls = py_registry[operator_id]
            hrp = getattr(op_cls, "human_required_params", [])
            hpp = getattr(op_cls, "human_param_prompts", {})
        else:
            continue

        for param_name in hrp:
            # Always collect human-required params — never trust AI-generated values
            # for params the operator declared as human-required. Include the AI's
            # current value as current_value so the frontend can pre-fill the input.
            missing.append({
                "step_id": step_id,
                "operator_id": operator_id,
                "param": param_name,
                "prompt": hpp.get(param_name, f"Enter value for '{param_name}':"),
                "current_value": params.get(param_name) or "",
            })

    return missing


class ResolutionProcessor(BaseProcessor):
    job_type = JobType.RESOLUTION

    async def process(self, db: AsyncSession, job: Job) -> dict:
        issue_id = job.payload.get("issue_id")
        execution_id = job.payload.get("execution_id")
        if not issue_id:
            raise ValueError("Job payload missing issue_id")

        # Resolve execution record (pre-created by trigger endpoint)
        if execution_id:
            result = await db.execute(
                select(Execution).where(Execution.id == uuid.UUID(execution_id))
            )
            execution = result.scalar_one_or_none()
        else:
            execution = None

        if not execution:
            # Fallback: create execution record here if not pre-created
            execution = Execution(
                gitlab_issue_id=int(issue_id) if str(issue_id).isdigit() else None,
                status=ExecutionStatus.PENDING,
            )
            db.add(execution)
            await db.commit()
            await db.refresh(execution)

        execution_id = str(execution.id)

        # Look up the Alert by gitlab_issue_id to get the alert_id for WebSocket events
        alert_id: str | None = None
        if str(issue_id).isdigit():
            result = await db.execute(
                select(Alert).where(Alert.gitlab_issue_id == int(issue_id))
            )
            alert = result.scalar_one_or_none()
            if alert:
                alert_id = str(alert.id)
                alert.status = AlertStatus.RESOLVING
                execution.alert_id = alert.id
                await db.commit()

        # event room is alert UUID when available; falls back to issue-N
        room = alert_id or f"issue-{issue_id}"

        await db.execute(
            update(Execution)
            .where(Execution.id == uuid.UUID(execution_id))
            .values(status=ExecutionStatus.PENDING)
        )
        await db.commit()

        # Signal to the frontend WebSocket that a new run is starting.
        await emit(room, "WORKFLOW", "session_reset", {"execution_id": execution_id})

        initial_state: dict = {
            "issue_id": str(issue_id),
            "execution_id": execution_id,
            "alert_id": alert_id,
            "issue_data": {},
            "plan": {},
            "generated_config": {},
            "human_inputs_needed": [],
            "awaiting_human_input": False,
            "dag_code": "",
            "validation_errors": [],
            "execution_logs": "",
            "execution_status": "pending",
            "pipeline_id": None,
            "approval_status": "pending",
            "retry_count": 0,
            "fix_history": [],
            "escalated": False,
        }

        graph = create_resolution_graph()
        thread_config = {"configurable": {"thread_id": f"resolution-{issue_id}-{execution_id}"}}

        awaiting_input = False
        try:
            # Stream Phase 1 — graph pauses BEFORE APPROVAL_NODE (or ends at HUMAN_INPUT_GATE)
            async for chunk in graph.astream(initial_state, config=thread_config):
                for node_name, node_output in chunk.items():
                    if node_name == "__interrupt__":
                        continue
                    if node_name == "HUMAN_INPUT_GATE_NODE" and node_output.get("awaiting_human_input"):
                        awaiting_input = True
                    await _update_execution_from_node(db, execution_id, node_name, node_output)
        except Exception as exc:
            logger.error("resolution_phase1_graph_error", execution_id=execution_id, error=str(exc))
            await emit(room, "ESCALATE_NODE", "node_error", {"msg": f"Phase 1 failed: {exc}"})
            await emit(room, "ESCALATE_NODE", "workflow_complete", {"status": "failed"})
            await db.execute(
                update(Execution)
                .where(Execution.id == uuid.UUID(execution_id))
                .values(status=ExecutionStatus.FAILED)
            )
            await db.commit()
            raise

        # HUMAN_INPUT_GATE_NODE already emitted the event and wrote AWAITING_INPUT to DB
        if awaiting_input:
            logger.info("resolution_phase1_awaiting_input", execution_id=execution_id)
            return {"execution_id": execution_id, "issue_id": issue_id, "awaiting_input": True}

        # No human input needed — emit APPROVAL_NODE checkpoint
        await emit(
            room,
            "APPROVAL_NODE",
            "checkpoint",
            {
                "msg": "Awaiting human approval for first execution",
                "dag_id": generated_config.get("dag_id"),
                "steps": len(generated_config.get("steps", [])),
            },
        )

        # Persist Phase 1 state to Execution so Phase 2 can reconstruct it
        await db.execute(
            update(Execution)
            .where(Execution.id == uuid.UUID(execution_id))
            .values(
                status=ExecutionStatus.VALIDATING,
                dag_config=generated_config,
                compiled_dag=final.get("dag_code"),
                resolution_plan=final.get("plan"),
                validation_errors=final.get("validation_errors", []),
                validation_passed=not bool(final.get("validation_errors")),
                retry_count=final.get("retry_count", 0),
            )
        )
        await db.commit()

        logger.info(
            "resolution_phase1_complete",
            execution_id=execution_id,
            issue_id=issue_id,
            dag_id=generated_config.get("dag_id"),
        )
        return {"execution_id": execution_id, "issue_id": issue_id}


class ResolutionInputResumeProcessor(BaseProcessor):
    """
    Resumes Phase 1 after the user has supplied missing human-required parameters.

    Skips ISSUE_FETCH → PLANNER → GENERATOR (already done).
    Runs: COMPILER_NODE → VALIDATOR_NODE → emit APPROVAL_NODE checkpoint → save → VALIDATING.
    """
    job_type = JobType.RESOLUTION_INPUT_RESUME

    async def process(self, db: AsyncSession, job: Job) -> dict:
        execution_id = job.payload.get("execution_id")
        if not execution_id:
            raise ValueError("Job payload missing execution_id")

        result = await db.execute(
            select(Execution).where(Execution.id == uuid.UUID(execution_id))
        )
        execution = result.scalar_one_or_none()
        if not execution:
            raise ValueError(f"Execution not found: {execution_id}")

        alert_id: str | None = str(execution.alert_id) if execution.alert_id else None
        issue_id = str(execution.gitlab_issue_id or "")
        room = alert_id or f"issue-{issue_id}"

        generated_config = execution.dag_config or {}

        await emit(room, "USER_INPUT_NODE", "node_complete", {
            "msg": "Human inputs received — resuming compilation",
        })

        # Reconstruct state and run COMPILER + VALIDATOR directly
        state: dict = {
            "issue_id": issue_id,
            "alert_id": alert_id,
            "issue_data": {},
            "plan": execution.resolution_plan or {},
            "generated_config": generated_config,
            "dag_code": "",
            "yaml_plan": "",
            "validation_errors": [],
            "execution_logs": "",
            "execution_status": "pending",
            "pipeline_id": None,
            "approval_status": "pending",
            "retry_count": execution.retry_count or 0,
            "fix_history": [],
            "escalated": False,
        }

        try:
            state = await COMPILER_NODE(state)
            state = await VALIDATOR_NODE(state)
        except Exception as exc:
            logger.error("resolution_input_resume_error", execution_id=execution_id, error=str(exc))
            await emit(room, "ESCALATE_NODE", "node_error", {"msg": f"Resume failed: {exc}"})
            await emit(room, "ESCALATE_NODE", "workflow_complete", {"status": "failed"})
            await db.execute(
                update(Execution)
                .where(Execution.id == uuid.UUID(execution_id))
                .values(status=ExecutionStatus.FAILED)
            )
            await db.commit()
            raise

        # Emit APPROVAL_NODE checkpoint
        await emit(
            room,
            "APPROVAL_NODE",
            "checkpoint",
            {
                "msg": "Awaiting human approval for first execution",
                "dag_id": generated_config.get("dag_id"),
                "steps": len(generated_config.get("steps", [])),
            },
        )

        await db.execute(
            update(Execution)
            .where(Execution.id == uuid.UUID(execution_id))
            .values(
                status=ExecutionStatus.VALIDATING,
                dag_config=generated_config,
                compiled_dag=state.get("dag_code"),
                validation_errors=state.get("validation_errors", []),
                validation_passed=not bool(state.get("validation_errors")),
                human_inputs_needed=None,
            )
        )
        await db.commit()

        logger.info("resolution_input_resume_complete", execution_id=execution_id)
        return {"execution_id": execution_id}


async def _update_execution_from_node(
    db: AsyncSession, execution_id: str, node_name: str, node_output: dict
) -> None:
    """Update Execution record incrementally as resolution nodes complete."""
    updates: dict = {}

    if node_name == "PLANNER_NODE" and node_output.get("plan"):
        updates["resolution_plan"] = node_output["plan"]
        updates["status"] = ExecutionStatus.PENDING

    elif node_name == "GENERATOR_NODE" and node_output.get("generated_config"):
        updates["dag_config"] = node_output["generated_config"]
        # Keep status as PENDING — only set VALIDATING at the end of Phase 1
        # when compiled_dag is also saved atomically. Setting VALIDATING here
        # creates a race where the approval endpoint fires before COMPILER_NODE
        # runs, causing Phase 2 to start with empty dag_code.

    elif node_name == "HUMAN_INPUT_GATE_NODE" and node_output.get("awaiting_human_input"):
        updates["status"] = ExecutionStatus.AWAITING_INPUT
        updates["dag_config"] = node_output.get("generated_config") or {}
        updates["resolution_plan"] = node_output.get("plan")
        updates["human_inputs_needed"] = node_output.get("human_inputs_needed", [])
        updates["retry_count"] = node_output.get("retry_count", 0)

    elif node_name == "COMPILER_NODE" and node_output.get("dag_code") is not None:
        updates["compiled_dag"] = node_output["dag_code"]
        updates["status"] = ExecutionStatus.COMPILING

    elif node_name == "VALIDATOR_NODE":
        errors = node_output.get("validation_errors", [])
        updates["validation_errors"] = errors
        updates["validation_passed"] = not bool(errors)

    elif node_name == "EXECUTION_NODE" and node_output.get("pipeline_id"):
        updates["gitlab_pipeline_id"] = node_output["pipeline_id"]
        updates["status"] = ExecutionStatus.RUNNING

    elif node_name in ("UPDATE_ISSUE_NODE", "ESCALATE_NODE"):
        status = node_output.get("execution_status", "failed")
        updates["status"] = ExecutionStatus.SUCCESS if status == "success" else ExecutionStatus.FAILED
        updates["retry_count"] = node_output.get("retry_count", 0)
        if node_output.get("execution_logs"):
            updates["execution_logs"] = node_output["execution_logs"]

    if updates:
        await db.execute(
            update(Execution).where(Execution.id == uuid.UUID(execution_id)).values(**updates)
        )
        await db.commit()
