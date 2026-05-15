"""
Resolution LangGraph workflow — exact node structure as specified.

Nodes + transitions:
  ISSUE_FETCH_NODE → PLANNER_NODE → GENERATOR_NODE → COMPILER_NODE
  → VALIDATOR_NODE
    valid     → APPROVAL_NODE (interrupt on first run; skip on retry)
              → EXECUTION_NODE
                → GITLAB_PIPELINE_NODE
                    ci_success  → AIRFLOW_DEPLOY_NODE → AIRFLOW_MONITOR_NODE
                                    airflow_success → UPDATE_ISSUE_NODE → END
                                    airflow_fail + retry < 3 → FIX_NODE → COMPILER/VALIDATOR → EXECUTION (loop)
                                    airflow_fail + retry >= 3 → ESCALATE_NODE → END
                    ci_fail + retry < 3 → FIX_NODE → COMPILER/VALIDATOR → EXECUTION (loop)
                    ci_fail + retry >= 3 → ESCALATE_NODE → END
    invalid, retry < 3   → FIX_NODE → VALIDATOR_NODE  (loop)
    invalid, retry >= 3  → ESCALATE_NODE → END

Global safety:
  KILL_SWITCH_NODE — checked inside EXECUTION_NODE.
  POLICY_VIOLATION_NODE — checked as a conditional edge guard before COMPILER_NODE.

Retry behaviour:
  - First run: creates branch + MR + triggers CI.
  - Subsequent retries: pushes a new commit to the SAME branch (no new MR).
    The updated DAG file is picked up by Airflow git-sync automatically.
  - Maximum 3 retry attempts total.
"""

from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timezone
from typing import TypedDict, Optional

from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver

from app.workflows.events import emit
from app.services.gitlab_service import GitLabClient
from app.services.validation_engine import ValidationEngine, YAMLValidator
from app.services.yaml_compiler import YAMLCompiler
from app.services.airflow_client import AirflowClient
from app.agents.planner import create_resolution_plan
from app.agents.config_generator import generate_dag_config
from app.agents.fix_agent import suggest_fixes
from app.agents.log_analyzer import analyze_logs
from app.registry.operator_registry import list_operators
from app.core.guardrails import check_kill_switch, validate_dag_config_safety
from app.core.logging import logger
from app.database import AsyncSessionLocal


# ─────────────────────────────────────────────────────────────────────────────
# State Definition
# ─────────────────────────────────────────────────────────────────────────────

class ResolutionState(TypedDict, total=False):
    issue_id: str
    execution_id: Optional[str]  # DB execution UUID — passed through for human-input gate event
    alert_id: Optional[str]    # used for event routing (same room_id as triage)

    # ISSUE_FETCH_NODE
    issue_data: dict

    # PLANNER_NODE
    plan: dict

    # GENERATOR_NODE  (AI outputs JSON config — never raw DAG code)
    generated_config: dict

    # HUMAN_INPUT_GATE_NODE
    human_inputs_needed: list   # [{step_id, operator_id, param, prompt, current_value}]
    awaiting_human_input: bool  # True = graph ended to wait for human input

    # COMPILER_NODE   (backend compiles config to YAML plan)
    dag_code: str          # kept for backwards-compat with Execution DB column (stores yaml_plan)
    yaml_plan: str         # canonical YAML DSL output

    # VALIDATOR_NODE
    validation_errors: list

    # EXECUTION_NODE
    execution_logs: str
    execution_status: str        # pending | running | success | failed
    pipeline_id: Optional[int]
    push_timestamp: Optional[datetime]   # UTC datetime of last git push (for git-sync wait)

    # GITLAB_PIPELINE_NODE
    gitlab_pipeline_status: Optional[str]  # success | failed | cancelled

    # AIRFLOW_DEPLOY_NODE / AIRFLOW_MONITOR_NODE
    airflow_dag_run_id: Optional[str]
    airflow_run_status: Optional[str]

    # Human approval gate (first execution only)
    approval_status: str    # pending | approved

    # Retry / escalation
    retry_count: int
    fix_history: list
    escalated: bool

    # Branch pushed for this resolution
    branch_name: Optional[str]
    mr_url: Optional[str]
    mr_iid: Optional[int]

    error: Optional[str]


# ─────────────────────────────────────────────────────────────────────────────
# Shared helpers
# ─────────────────────────────────────────────────────────────────────────────

def _room(state: ResolutionState) -> str:
    return state.get("alert_id") or f"issue-{state['issue_id']}"


def _make_branch_name(title: str, issue_iid: str | int) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:50]
    return f"fix/{slug}-{issue_iid}"


def _build_ci_yml(dag_id: str, issue_id: str, alert_id: str | None, s3_bucket: str, s3_key: str) -> str:
    """
    Generate .gitlab-ci.yml with two stages:
      validate — run validate.py against resolution.yaml (fails pipeline on any error)
      upload   — upload the validated YAML to S3 so alert_executor can fetch it

    S3 credentials are read from GitLab CI/CD variables (never hardcoded):
      AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_REGION, S3_ENDPOINT_URL
    """
    safe_issue = _ci_safe(str(issue_id), 20)
    safe_dag   = _ci_safe(dag_id, 60)

    out: list[str] = [
        f"# AI-generated resolution pipeline for issue {safe_issue}",
        "# Do not edit manually — generated by AI Alert Triage Platform",
        "",
        "# Fire only on push events (not on MR detached pipelines)",
        "workflow:",
        "  rules:",
        "    - if: '$CI_PIPELINE_SOURCE == \"push\"'",
        "",
        "stages:",
        "  - validate",
        "  - upload",
        "",
        "variables:",
        f'  ISSUE_ID: "{safe_issue}"',
        f'  DAG_ID: "{safe_dag}"',
        f'  S3_BUCKET: "{s3_bucket}"',
        f'  S3_KEY: "{s3_key}"',
        "",
        "validate-yaml:",
        "  stage: validate",
        "  image: python:3.11-slim",
        "  script:",
        "    - pip install --quiet pyyaml jsonschema",
        "    - python validate.py resolution.yaml",
        "",
        "upload-to-s3:",
        "  stage: upload",
        "  needs: [validate-yaml]",
        "  image: python:3.11-slim",
        "  script:",
        "    - pip install --quiet awscli",
        "    - |",
        "      if [ -n \"$S3_ENDPOINT_URL\" ]; then",
        "        aws s3 cp resolution.yaml s3://${S3_BUCKET}/${S3_KEY} --endpoint-url \"$S3_ENDPOINT_URL\"",
        "      else",
        "        aws s3 cp resolution.yaml s3://${S3_BUCKET}/${S3_KEY}",
        "      fi",
        f'    - echo "Uploaded resolution.yaml to s3://${{S3_BUCKET}}/${{S3_KEY}}"',
    ]

    return "\n".join(out)


def _ci_safe(s: str, maxlen: int = 80) -> str:
    return re.sub(r'[\"\'\n\r`$\\:#]', "", str(s))[:maxlen].strip()


def _build_validate_py(allowed_operators: list[str]) -> str:
    """
    Generate the standalone validate.py script that the CI validate stage runs.
    It is a self-contained Python script (no local imports) so it works in a
    plain python:3.11-slim Docker image with only pyyaml and jsonschema installed.
    """
    ops_repr = repr(sorted(allowed_operators))
    return f'''\
#!/usr/bin/env python3
"""
validate.py — strict YAML plan validator for the AI Alert Triage Platform.
Run: python validate.py resolution.yaml
Exit 0 = valid, non-zero = invalid (CI fails).
"""
import sys
import json
import yaml
import jsonschema

ALLOWED_OPERATORS = {ops_repr}

YAML_SCHEMA = {{
    "type": "object",
    "required": ["id", "version", "steps"],
    "additionalProperties": False,
    "properties": {{
        "id":       {{"type": "string", "minLength": 1}},
        "version":  {{"type": "integer", "enum": [1]}},
        "alert_id": {{"type": "string"}},
        "steps": {{
            "type": "array",
            "minItems": 1,
            "items": {{
                "type": "object",
                "required": ["id", "operator", "params"],
                "additionalProperties": False,
                "properties": {{
                    "id":         {{"type": "string", "minLength": 1}},
                    "operator":   {{"type": "string", "minLength": 1}},
                    "params":     {{"type": "object"}},
                    "timeout":    {{"type": "integer", "minimum": 1, "maximum": 86400}},
                    "retry":      {{"type": "integer", "minimum": 0, "maximum": 5}},
                    "depends_on": {{"type": "array", "items": {{"type": "string"}}}},
                }},
            }},
        }},
    }},
}}


def fail(msg: str) -> None:
    print(f"VALIDATION ERROR: {{msg}}", file=sys.stderr)
    sys.exit(1)


def main(path: str) -> None:
    # 1. Parse YAML
    try:
        with open(path) as fh:
            raw = yaml.safe_load(fh)
    except yaml.YAMLError as exc:
        fail(f"YAML parse error: {{exc}}")

    if not isinstance(raw, dict):
        fail("Root must be a YAML mapping")

    # 2. JSON Schema validation (strict — additionalProperties=False)
    try:
        jsonschema.validate(instance=raw, schema=YAML_SCHEMA)
    except jsonschema.ValidationError as exc:
        fail(f"Schema error: {{exc.message}} (path: {{list(exc.absolute_path)}})")

    # 3. Operator whitelist
    step_ids = set()
    for step in raw.get("steps", []):
        sid = step.get("id", "?")
        op  = step.get("operator", "")

        if op not in ALLOWED_OPERATORS:
            fail(
                f"Step \'{{sid}}\': operator \'{{op}}\' is not in the allowed whitelist.\\n"
                f"Allowed operators: {{sorted(ALLOWED_OPERATORS)}}"
            )

        # 4. Duplicate step ID check
        if sid in step_ids:
            fail(f"Duplicate step id: \'{{sid}}\'")
        step_ids.add(sid)

    # 5. depends_on references
    for step in raw.get("steps", []):
        for dep in step.get("depends_on", []):
            if dep not in step_ids:
                fail(f"Step \'{{step[\'id\']}}\' depends_on unknown step \'{{dep}}\'")

    # 6. Cycle detection
    graph = {{s["id"]: s.get("depends_on", []) for s in raw["steps"]}}
    visited, in_stack = set(), set()

    def has_cycle(node):
        visited.add(node)
        in_stack.add(node)
        for nb in graph.get(node, []):
            if nb not in visited:
                if has_cycle(nb):
                    return True
            elif nb in in_stack:
                return True
        in_stack.discard(node)
        return False

    for node in graph:
        if node not in visited and has_cycle(node):
            fail("Dependency graph contains a cycle")

    print(f"OK: resolution.yaml is valid ({{len(raw['steps'])}} steps, all operators whitelisted)")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python validate.py <path-to-yaml>", file=sys.stderr)
        sys.exit(1)
    main(sys.argv[1])
'''


async def _get_operators() -> list[dict]:
    from app.registry.operator_registry import SEED_OPERATORS
    builtin_ids = {op["operator_id"] for op in SEED_OPERATORS}

    async with AsyncSessionLocal() as db:
        ops = await list_operators(db)
    return [
        {
            "operator_id": o.operator_id,
            "version": o.version,
            "name": o.name,
            "description": o.description,
            "parameters_schema": o.parameters_schema,
            "preferred": o.operator_id in builtin_ids,
            **({"human_required_params": o.human_required_params} if o.human_required_params else {}),
        }
        for o in ops
    ]


# ─────────────────────────────────────────────────────────────────────────────
# Nodes
# ─────────────────────────────────────────────────────────────────────────────

async def ISSUE_FETCH_NODE(state: ResolutionState) -> ResolutionState:
    room = _room(state)
    await emit(room, "ISSUE_FETCH_NODE", "node_start", {"msg": f"Fetching issue #{state['issue_id']}"})

    try:
        gitlab = GitLabClient()
        issue = await gitlab.get_issue(int(state["issue_id"]))
    except Exception as exc:
        await emit(room, "ISSUE_FETCH_NODE", "node_error", {"msg": str(exc)})
        raise

    await emit(room, "ISSUE_FETCH_NODE", "node_complete", {"title": issue.get("title")})
    return {**state, "issue_data": issue, "retry_count": 0, "fix_history": [], "escalated": False}


async def PLANNER_NODE(state: ResolutionState) -> ResolutionState:
    room = _room(state)
    await emit(room, "PLANNER_NODE", "node_start", {"msg": "Building structured resolution plan"})

    ops = await _get_operators()
    issue = state["issue_data"]
    labels = issue.get("labels", [])
    env = next((lbl for lbl in labels if lbl in ("production", "staging", "dev")), "dev")

    try:
        plan = await create_resolution_plan(
            issue_data=issue,
            root_cause=state.get("issue_data", {}).get("description", ""),
            available_operators=ops,
            environment=env,
        )
    except Exception as exc:
        await emit(room, "PLANNER_NODE", "node_error", {"msg": str(exc)})
        raise

    await emit(
        room, "PLANNER_NODE", "node_complete",
        {"steps": len(plan.steps), "risk_level": plan.risk_level, "requires_approval": plan.requires_approval},
    )
    return {**state, "plan": plan.model_dump()}


async def GENERATOR_NODE(state: ResolutionState) -> ResolutionState:
    room = _room(state)
    await emit(room, "GENERATOR_NODE", "node_start", {"msg": "Generating JSON DAG config (not code)"})

    ops = await _get_operators()
    try:
        config = await generate_dag_config(
            plan=state["plan"],
            available_operators=ops,
            issue_id=state["issue_id"],
        )
    except Exception as exc:
        await emit(room, "GENERATOR_NODE", "node_error", {"msg": str(exc)})
        raise

    await emit(
        room, "GENERATOR_NODE", "node_complete",
        {"dag_id": config.dag_id, "steps": len(config.steps), "operators": config.operator_whitelist},
    )
    return {**state, "generated_config": config.model_dump()}


async def HUMAN_INPUT_GATE_NODE(state: ResolutionState) -> ResolutionState:
    """
    Checks every step for human-required params that the LLM left as null.
    If any are found: emits user_input_required event and sets awaiting_human_input=True
    so the graph exits to END and the worker pauses for human input collection.
    Only when all human-required params are present does the graph continue to COMPILER_NODE.
    """
    room = _room(state)
    generated_config = state.get("generated_config", {})
    steps = generated_config.get("steps", [])

    inputs_needed: list[dict] = []

    async with AsyncSessionLocal() as db:
        from sqlalchemy import select as _select
        from app.models.operator import Operator as _OperatorModel
        result = await db.execute(_select(_OperatorModel))
        op_map = {op.operator_id: op for op in result.scalars().all()}

    for step in steps:
        step_id = step.get("step_id", "?")
        operator_id = step.get("operator_id", "")
        params = step.get("parameters") or {}

        op = op_map.get(operator_id)
        if not op:
            continue

        human_required = op.human_required_params or []
        human_prompts = op.human_param_prompts or {}

        for param_name in human_required:
            if params.get(param_name) is None:
                inputs_needed.append({
                    "step_id": step_id,
                    "operator_id": operator_id,
                    "param": param_name,
                    "prompt": human_prompts.get(param_name, f"Enter value for '{param_name}':"),
                    "current_value": "",
                })

    if inputs_needed:
        await emit(
            room,
            "USER_INPUT_NODE",
            "user_input_required",
            {
                "msg": f"{len(inputs_needed)} parameter(s) require human input before compilation",
                "inputs_needed": inputs_needed,
                "execution_id": state.get("execution_id"),
            },
        )
        return {**state, "human_inputs_needed": inputs_needed, "awaiting_human_input": True}

    return {**state, "human_inputs_needed": [], "awaiting_human_input": False}


async def COMPILER_NODE(state: ResolutionState) -> ResolutionState:
    """
    Compile the AI-generated JSON config into a YAML resolution plan.
    The YAML is what gets pushed to GitLab and validated by CI — not Python code.
    """
    room = _room(state)
    await emit(room, "COMPILER_NODE", "node_start", {"msg": "Compiling JSON config to YAML plan"})

    try:
        compiler = YAMLCompiler()
        yaml_plan = compiler.compile(
            state["generated_config"],
            alert_id=state.get("alert_id"),
        )
    except Exception as exc:
        await emit(room, "COMPILER_NODE", "node_error", {"msg": str(exc)})
        raise

    lines = len(yaml_plan.splitlines())
    await emit(room, "COMPILER_NODE", "node_complete", {"lines": lines})
    # Store in both dag_code (DB column) and yaml_plan (state field) for compatibility
    return {**state, "dag_code": yaml_plan, "yaml_plan": yaml_plan}


async def VALIDATOR_NODE(state: ResolutionState) -> ResolutionState:
    """
    Two-pass validation:
    Pass 1 — validate the JSON DAGConfig (operator whitelist, params, deps, policy)
    Pass 2 — validate the compiled YAML plan (schema, operator whitelist, param schemas)
    """
    room = _room(state)
    await emit(room, "VALIDATOR_NODE", "node_start", {"msg": "Running 5-layer validation (JSON + YAML)"})

    errors: list[str] = []

    # Pass 1: JSON DAGConfig validation (operator registry, parameter schemas, guardrails)
    try:
        async with AsyncSessionLocal() as db:
            engine = ValidationEngine()
            json_result = await engine.validate(state["generated_config"], db)
        errors.extend(json_result.errors)
        if json_result.fixed_issues:
            await emit(room, "VALIDATOR_NODE", "node_start", {
                "msg": f"Auto-fixed {len(json_result.fixed_issues)} issue(s)",
                "fixes": json_result.fixed_issues,
            })
    except Exception as exc:
        await emit(room, "VALIDATOR_NODE", "node_error", {"msg": str(exc)})
        raise

    # Pass 2: YAML plan validation (only if a yaml_plan exists and pass 1 was clean)
    yaml_plan = state.get("yaml_plan") or state.get("dag_code", "")
    if yaml_plan and not errors:
        yaml_validator = YAMLValidator()
        yaml_result = yaml_validator.validate(yaml_plan)
        errors.extend(yaml_result.errors)

    passed = len(errors) == 0
    await emit(
        room, "VALIDATOR_NODE",
        "node_complete" if passed else "node_error",
        {"passed": passed, "errors": errors},
    )
    return {**state, "validation_errors": errors, "generated_config": state["generated_config"]}


async def FIX_NODE(state: ResolutionState) -> ResolutionState:
    room = _room(state)
    errors = state.get("validation_errors", []) or [state.get("error", "Unknown error")]
    retry_count = state.get("retry_count", 0)

    await emit(
        room, "FIX_NODE", "node_start",
        {"msg": f"Attempting AI fix (attempt {retry_count + 1}/3)", "errors": errors[:5], "attempt": retry_count + 1},
    )

    ops = await _get_operators()
    try:
        fix = await suggest_fixes(
            dag_config=state["generated_config"],
            validation_errors=errors,
            available_operators=ops,
        )
    except Exception as exc:
        await emit(room, "FIX_NODE", "node_error", {"msg": str(exc)})
        raise

    history = list(state.get("fix_history", []))
    history.append({"attempt": retry_count + 1, "changes": fix.changes_made})

    await emit(
        room, "FIX_NODE", "node_complete",
        {"changes": fix.changes_made, "unable_to_fix": fix.unable_to_fix},
    )
    return {
        **state,
        "generated_config": fix.fixed_config,
        "retry_count": retry_count + 1,
        "fix_history": history,
    }


async def APPROVAL_NODE(state: ResolutionState) -> ResolutionState:
    """
    Human approval gate — required on the FIRST execution only.
    Graph compiled with interrupt_before=["APPROVAL_NODE"].
    """
    room = _room(state)
    await emit(
        room, "APPROVAL_NODE", "checkpoint",
        {
            "msg": "Awaiting human approval for first execution",
            "dag_id": state.get("generated_config", {}).get("dag_id"),
            "steps": len(state.get("generated_config", {}).get("steps", [])),
        },
    )
    return state


async def EXECUTION_NODE(state: ResolutionState) -> ResolutionState:
    """
    Push resolution.yaml + validate.py + .gitlab-ci.yml to GitLab.

    The CI pipeline runs two stages:
      validate — runs validate.py against resolution.yaml (fails on any error)
      upload   — uploads the validated YAML to S3 for alert_executor to consume

    First run:  create branch → push → create MR → wait for pipeline.
    Retry:      push updated resolution.yaml to the SAME branch (MR already exists).
    """
    from app.config import get_settings as _get_settings
    _settings = _get_settings()

    room = _room(state)

    try:
        check_kill_switch()
    except RuntimeError as exc:
        await emit(room, "EXECUTION_NODE", "node_error", {"msg": str(exc)})
        return {**state, "execution_status": "failed", "error": str(exc)}

    is_retry = bool(state.get("branch_name"))
    branch_name = state.get("branch_name") or ""
    prev_pipeline_id = state.get("pipeline_id") or 0

    await emit(room, "EXECUTION_NODE", "node_start", {
        "msg": "Pushing YAML plan to GitLab" if not is_retry else f"Pushing updated YAML to branch {branch_name!r}",
        "retry": is_retry,
    })

    try:
        gitlab = GitLabClient()
        issue_data = state.get("issue_data") or {}
        if not issue_data:
            issue_data = await gitlab.get_issue(int(state["issue_id"]))

        issue_title = issue_data.get("title", f"issue-{state['issue_id']}")
        issue_iid   = int(state["issue_id"])
        dag_id      = state.get("generated_config", {}).get("dag_id", f"dag_{state['issue_id']}")
        yaml_plan   = state.get("yaml_plan") or state.get("dag_code", "")
        plan        = state.get("plan", {})
        alert_id    = state.get("alert_id")

        # Deterministic S3 key: alerts/{YYYY-MM-DD}/{dag_id}.yaml
        s3_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        s3_key  = f"alerts/{s3_date}/{dag_id}.yaml"

        retry_count = state.get("retry_count", 0)
        commit_msg  = (
            f"fix: AI-generated resolution for issue #{issue_iid} (attempt {retry_count + 1})\n\n"
            f"{issue_title}\n\nAutomated by AI Alert Triage Platform"
        )

        # Build CI pipeline and standalone validate.py
        from app.registry.operator_registry import SEED_OPERATORS as _SEED_OPS
        allowed_ops = [op["operator_id"] for op in _SEED_OPS]

        ci_yml      = _build_ci_yml(dag_id, str(issue_iid), alert_id, _settings.s3_bucket, s3_key)
        validate_py = _build_validate_py(allowed_ops)

        if not is_retry:
            branch_name = _make_branch_name(issue_title, issue_iid)
            default_branch = await gitlab.get_default_branch()

            await emit(room, "EXECUTION_NODE", "node_start", {
                "msg": f"Creating branch {branch_name!r} — pushing YAML plan + CI",
                "branch": branch_name,
                "dag_id": dag_id,
                "s3_key": s3_key,
            })

            # Atomic commit — branch fork + files in one API call (avoids duplicate pipelines)
            await gitlab.push_files(
                branch=branch_name,
                files=[
                    {"file_path": "resolution.yaml", "content": yaml_plan},
                    {"file_path": "validate.py",     "content": validate_py},
                    {"file_path": ".gitlab-ci.yml",  "content": ci_yml},
                ],
                commit_message=commit_msg,
                start_branch=default_branch,
            )

            mr = await gitlab.create_merge_request(
                source_branch=branch_name,
                title=f"[AI Fix] {issue_title[:80]}",
                description=(
                    f"## AI-Generated Resolution\n\n"
                    f"Auto-created to resolve **issue #{issue_iid}**.\n\n"
                    f"### What's included\n"
                    f"- `resolution.yaml` — declarative YAML resolution plan\n"
                    f"- `validate.py` — strict YAML validator (runs in CI)\n"
                    f"- `.gitlab-ci.yml` — validate → upload-to-S3 pipeline\n\n"
                    f"### S3 destination\n"
                    f"`s3://{_settings.s3_bucket}/{s3_key}`\n\n"
                    f"### Resolution plan\n"
                    f"{plan.get('description', 'See resolution.yaml for details.')}\n\n"
                    f"**Risk level:** {plan.get('risk_level', 'medium')}"
                ),
                issue_iid=issue_iid,
            )
            mr_url = mr.get("web_url")
            mr_iid = mr.get("iid")
        else:
            # Retry: push updated YAML + refreshed validate.py + refreshed CI
            await gitlab.push_files(
                branch=branch_name,
                files=[
                    {"file_path": "resolution.yaml", "content": yaml_plan},
                    {"file_path": "validate.py",     "content": validate_py},
                    {"file_path": ".gitlab-ci.yml",  "content": ci_yml},
                ],
                commit_message=commit_msg,
            )
            mr_url = state.get("mr_url")
            mr_iid = state.get("mr_iid")

        push_timestamp = datetime.now(timezone.utc)

        await emit(room, "EXECUTION_NODE", "node_start", {"msg": "Waiting for GitLab pipeline to start…"})
        pipeline_id = await gitlab.wait_for_branch_pipeline(branch_name, min_pipeline_id=prev_pipeline_id)

    except Exception as exc:
        import httpx as _httpx
        detail = str(exc)
        if isinstance(exc, _httpx.HTTPStatusError):
            try:
                detail = f"{exc.response.status_code}: {exc.response.json()}"
            except Exception:
                detail = f"{exc.response.status_code}: {exc.response.text[:300]}"
        await emit(room, "EXECUTION_NODE", "node_error", {"msg": detail})
        logger.error("execution_node_gitlab_error", detail=detail)
        raise

    await emit(room, "EXECUTION_NODE", "node_complete", {
        "branch": branch_name,
        "pipeline_id": pipeline_id,
        "mr_url": mr_url,
        "mr_iid": mr_iid,
        "yaml_file": "resolution.yaml",
        "s3_key": s3_key,
    })
    return {
        **state,
        "pipeline_id": pipeline_id,
        "push_timestamp": push_timestamp,
        "execution_status": "running",
        "branch_name": branch_name,
        "mr_url": mr_url,
        "mr_iid": mr_iid,
        # Stash s3_key in state so AIRFLOW_DEPLOY_NODE can read it
        "generated_config": {**state.get("generated_config", {}), "_s3_key": s3_key},
    }


async def GITLAB_PIPELINE_NODE(state: ResolutionState) -> ResolutionState:
    """
    Poll GitLab CI until the pipeline finishes, then collect job logs.
    Sets gitlab_pipeline_status = 'success' | 'failed' | 'cancelled'.
    """
    room = _room(state)
    pipeline_id = state.get("pipeline_id")
    await emit(room, "GITLAB_PIPELINE_NODE", "node_start", {"msg": f"Monitoring GitLab CI pipeline #{pipeline_id}"})

    gitlab = GitLabClient()
    final_status = "unknown"

    # Poll up to 40 × 30 s = 20 minutes; emit a progress event every 2 minutes
    for i in range(40):
        info = await gitlab.get_pipeline_status(pipeline_id)
        final_status = info.get("status", "unknown")
        if final_status in ("success", "failed", "cancelled"):
            break
        elapsed_min = (i * 30) // 60
        if i % 4 == 0:  # every ~2 minutes
            await emit(room, "GITLAB_PIPELINE_NODE", "node_start", {
                "msg": f"CI pipeline running… ({elapsed_min}m elapsed, status: {final_status})",
                "pipeline_id": pipeline_id,
            })
        await asyncio.sleep(30)

    raw_logs = ""
    try:
        jobs = await gitlab.get_pipeline_jobs(pipeline_id)
        for job in jobs:
            try:
                raw_logs += f"\n--- {job['name']} ---\n{await gitlab.get_job_logs(job['id'])}"
            except Exception:
                pass
    except Exception:
        pass

    ci_passed = final_status == "success"
    error_msg = None if ci_passed else f"GitLab CI pipeline {pipeline_id} finished with status: {final_status}"

    await emit(room, "GITLAB_PIPELINE_NODE", "node_complete" if ci_passed else "node_error", {
        "pipeline_status": final_status,
        "logs_collected": bool(raw_logs),
    })
    return {
        **state,
        "gitlab_pipeline_status": final_status,
        "execution_logs": raw_logs[:8000],
        "error": error_msg,
    }


_STATIC_EXECUTOR_DAG = "alert_executor"


async def AIRFLOW_DEPLOY_NODE(state: ResolutionState) -> ResolutionState:
    """
    Trigger the static alert_executor DAG with the S3 path of the validated YAML.

    The CI pipeline (GitLab) already uploaded resolution.yaml to S3 in the upload
    stage.  We no longer need to wait for git-sync or deploy any dynamic DAG file.
    The static alert_executor DAG is always running — we just pass it the S3 key.
    """
    from app.config import get_settings as _get_settings
    _settings = _get_settings()

    room    = _room(state)
    issue_id = state["issue_id"]
    alert_id = state.get("alert_id")

    # S3 key was stored by EXECUTION_NODE inside generated_config._s3_key
    generated_config = state.get("generated_config", {})
    s3_key = generated_config.get("_s3_key", "")
    if not s3_key:
        # Reconstruct deterministically as a fallback
        dag_id  = generated_config.get("dag_id", f"dag_{issue_id}")
        s3_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        s3_key  = f"alerts/{s3_date}/{dag_id}.yaml"

    await emit(room, "AIRFLOW_DEPLOY_NODE", "node_start", {
        "msg": f"Triggering static Airflow DAG '{_STATIC_EXECUTOR_DAG}'",
        "s3_bucket": _settings.s3_bucket,
        "s3_key": s3_key,
    })

    try:
        airflow = AirflowClient()

        # alert_executor is a static DAG — ensure it is unpaused (idempotent)
        await airflow.unpause_dag(_STATIC_EXECUTOR_DAG)

        conf = {
            "s3_bucket":   _settings.s3_bucket,
            "s3_key":      s3_key,
            "issue_id":    issue_id,
            "alert_id":    alert_id,
            "retry_count": state.get("retry_count", 0),
        }
        dag_run_id = await airflow.trigger_dag_run(_STATIC_EXECUTOR_DAG, conf=conf)

    except Exception as exc:
        await emit(room, "AIRFLOW_DEPLOY_NODE", "node_error", {"msg": str(exc)})
        raise

    await emit(room, "AIRFLOW_DEPLOY_NODE", "node_complete", {
        "dag_id": _STATIC_EXECUTOR_DAG,
        "dag_run_id": dag_run_id,
        "s3_key": s3_key,
    })
    return {**state, "airflow_dag_run_id": dag_run_id}


async def AIRFLOW_MONITOR_NODE(state: ResolutionState) -> ResolutionState:
    """
    Poll the Airflow DAG run until it reaches a terminal state.
    On failure, collect task logs and run AI analysis to produce an error summary
    that FIX_NODE can use to repair the DAG.
    """
    room = _room(state)
    dag_id     = _STATIC_EXECUTOR_DAG
    dag_run_id = state.get("airflow_dag_run_id", "")

    await emit(room, "AIRFLOW_MONITOR_NODE", "node_start", {
        "msg": f"Monitoring Airflow DAG run {dag_run_id!r}",
        "dag_id": dag_id,
        "dag_run_id": dag_run_id,
    })

    try:
        airflow = AirflowClient()
        final_state = await airflow.poll_dag_run(dag_id, dag_run_id, poll_interval=15, timeout_minutes=30)
    except Exception as exc:
        await emit(room, "AIRFLOW_MONITOR_NODE", "node_error", {"msg": str(exc)})
        raise

    task_logs = ""
    error_msg = None
    if final_state != "success":
        task_logs = await airflow.get_failed_task_logs(dag_id, dag_run_id)
        try:
            analysis = await analyze_logs(task_logs or f"DAG run finished: {final_state}", "Airflow execution")
            error_msg = analysis.failure_reason or f"Airflow DAG run ended with state: {final_state}"
        except Exception:
            error_msg = f"Airflow DAG run ended with state: {final_state}"

    resolved = final_state == "success"
    await emit(room, "AIRFLOW_MONITOR_NODE", "node_complete" if resolved else "node_error", {
        "airflow_state": final_state,
        "resolved": resolved,
        "failure_reason": error_msg,
    })
    return {
        **state,
        "airflow_run_status": final_state,
        "execution_status": "success" if resolved else "failed",
        "execution_logs": (state.get("execution_logs", "") + "\n\n" + task_logs)[:8000],
        "error": error_msg,
    }


async def UPDATE_ISSUE_NODE(state: ResolutionState) -> ResolutionState:
    room = _room(state)
    await emit(room, "UPDATE_ISSUE_NODE", "node_start", {"msg": "Updating GitLab issue"})

    status = state.get("execution_status", "unknown")
    emoji  = "✅" if status == "success" else "❌"

    s3_key   = state.get("generated_config", {}).get("_s3_key", "N/A")
    comment = f"""## Automated Resolution {emoji}

**GitLab Pipeline:** {state.get('pipeline_id')}
**Airflow DAG:** `{_STATIC_EXECUTOR_DAG}` — run `{state.get('airflow_dag_run_id', 'N/A')}`
**YAML plan:** `{s3_key}`
**Retries used:** {state.get('retry_count', 0)} / 3
**Final status:** {status}

### Execution Summary
{state.get('error') or 'Resolution completed successfully.'}

### Fix History
{chr(10).join(f"- Attempt {h['attempt']}: {', '.join(h['changes'][:3])}" for h in state.get('fix_history', []))}

*Automated by AI Alert Triage Platform*"""

    try:
        gitlab = GitLabClient()
        await gitlab.add_issue_comment(int(state["issue_id"]), comment)
        if status == "success":
            await gitlab.update_issue(int(state["issue_id"]), {
                "state_event": "close",
                "labels": "status::resolved",
            })
    except Exception as exc:
        await emit(room, "UPDATE_ISSUE_NODE", "node_error", {"msg": str(exc)})
        raise

    await emit(room, "UPDATE_ISSUE_NODE", "node_complete", {"closed": status == "success"})
    await emit(room, "UPDATE_ISSUE_NODE", "workflow_complete", {"status": status})
    return state


async def STORE_PATTERN_NODE(state: ResolutionState) -> ResolutionState:
    """
    After a successful resolution, extract a reusable pattern from the executed
    plan and store it in the vector database for future use.

    This is fire-and-forget: failures are logged but never surface to the user
    because the resolution is already complete at this point.
    """
    room = _room(state)
    try:
        plan = state.get("plan", {})
        config = state.get("generated_config", {})
        if not plan or not config:
            return state

        await emit(room, "STORE_PATTERN_NODE", "node_start", {
            "msg": "Extracting and storing resolution pattern for future use"
        })

        issue_data = state.get("issue_data", {})
        steps = config.get("steps", [])
        plan_rationale = plan.get("rationale", "")
        config_rationale = config.get("rationale", "")

        # Ask LLM to synthesise a reusable pattern from what worked
        from langchain_openai import ChatOpenAI
        from langchain_core.messages import SystemMessage, HumanMessage
        from app.config import get_settings as _gs
        _settings = _gs()

        llm = ChatOpenAI(
            model=_settings.llm_model,
            api_key=_settings.openai_api_key,
            temperature=0.2,
            max_tokens=1024,
        )
        prompt = f"""A resolution just succeeded. Extract a reusable pattern from it.

Issue resolved: {issue_data.get('title', '')}
Plan description: {plan.get('description', '')}
Steps executed: {json.dumps([{{'operator_id': s.get('operator_id'), 'description': s.get('description', '')}} for s in steps], indent=2)}
Planner rationale: {plan_rationale}
Config rationale: {config_rationale}

Return ONLY a JSON object with these fields:
{{
  "name": "short descriptive name for this pattern (e.g. 'Service Restart with Health Check')",
  "description": "one sentence describing what this pattern does",
  "applicable_when": "comma-separated list of alert scenarios where this pattern applies",
  "rationale": "2-3 sentences explaining WHY this sequence of steps works and what each step contributes",
  "tags": ["tag1", "tag2", "tag3"]
}}"""

        resp = await llm.ainvoke([
            SystemMessage(content="You extract reusable resolution patterns from successful incident remediations. Return only JSON."),
            HumanMessage(content=prompt),
        ])
        content = resp.content.strip()
        if content.startswith("```"):
            content = "\n".join(l for l in content.split("\n") if not l.strip().startswith("```"))

        pattern_data = json.loads(content)

        # Build step list from executed config steps
        pattern_steps = [
            {
                "operator_id": s.get("operator_id", ""),
                "description": s.get("description", ""),
                "typical_params": {
                    k: v for k, v in (s.get("parameters") or {}).items()
                    if v is not None
                },
            }
            for s in steps
        ]

        from app.services.pattern_store import PatternStore
        from app.database import AsyncSessionLocal
        store = PatternStore()
        async with AsyncSessionLocal() as db:
            pattern_id = await store.store_learned_pattern(
                db=db,
                name=pattern_data.get("name", "Learned Pattern"),
                description=pattern_data.get("description", ""),
                applicable_when=pattern_data.get("applicable_when", ""),
                steps=pattern_steps,
                rationale=pattern_data.get("rationale", ""),
                tags=pattern_data.get("tags", []),
            )

        await emit(room, "STORE_PATTERN_NODE", "node_complete", {
            "msg": f"Pattern '{pattern_data.get('name')}' stored for future reuse",
            "pattern_id": pattern_id,
        })
        logger.info("resolution_pattern_stored", pattern_id=pattern_id, issue_id=state.get("issue_id"))

    except Exception as exc:
        logger.warning("store_pattern_failed", error=str(exc))
        # Do not re-raise — pattern storage failure must never affect workflow outcome

    return state


async def ESCALATE_NODE(state: ResolutionState) -> ResolutionState:
    room = _room(state)
    await emit(room, "ESCALATE_NODE", "node_start", {
        "msg": "Max retries reached — escalating to on-call engineer",
        "retries": state.get("retry_count", 0),
        "last_error": state.get("error", ""),
    })

    comment = f"""## Automated Resolution Failed — Escalated to Human

The AI resolution system exhausted all {state.get('retry_count', 0)} retry attempts.

**Last error:** {state.get('error', 'Unknown')}

**Fix history:**
{chr(10).join(f"- Attempt {h['attempt']}: {', '.join(h['changes'][:3])}" for h in state.get('fix_history', []))}

**Action required:** Manual investigation needed.

*AI Alert Triage Platform — automated escalation*"""

    try:
        gitlab = GitLabClient()
        await gitlab.add_issue_comment(int(state["issue_id"]), comment)
        await gitlab.update_issue(int(state["issue_id"]), {"labels": "status::escalated,needs-human"})
    except Exception as exc:
        await emit(room, "ESCALATE_NODE", "node_error", {"msg": str(exc)})
        raise

    await emit(room, "ESCALATE_NODE", "node_complete", {"escalated": True})
    await emit(room, "ESCALATE_NODE", "workflow_complete", {"escalated": True, "status": "failed"})
    return {**state, "escalated": True}


# ─────────────────────────────────────────────────────────────────────────────
# Conditional edges
# ─────────────────────────────────────────────────────────────────────────────

def _route_after_validator(state: ResolutionState) -> str:
    errors = state.get("validation_errors", [])
    retry  = state.get("retry_count", 0)

    if errors:
        return "FIX_NODE" if retry < 3 else "ESCALATE_NODE"

    try:
        check_kill_switch()
        violations = validate_dag_config_safety(state.get("generated_config", {}))
        if violations:
            return "ESCALATE_NODE"
    except RuntimeError:
        return "ESCALATE_NODE"

    return "APPROVAL_NODE" if retry == 0 else "EXECUTION_NODE"


def _route_after_human_input_gate(state: ResolutionState) -> str:
    return END if state.get("awaiting_human_input") else "COMPILER_NODE"


def _route_after_fix(state: ResolutionState) -> str:
    return "COMPILER_NODE"


def _route_after_gitlab_pipeline(state: ResolutionState) -> str:
    ci_status = state.get("gitlab_pipeline_status", "failed")
    retry     = state.get("retry_count", 0)

    if ci_status == "success":
        return "AIRFLOW_DEPLOY_NODE"
    return "FIX_NODE" if retry < 3 else "ESCALATE_NODE"


def _route_after_airflow_monitor(state: ResolutionState) -> str:
    exec_status = state.get("execution_status", "failed")
    retry       = state.get("retry_count", 0)

    if exec_status == "success":
        return "UPDATE_ISSUE_NODE"
    return "FIX_NODE" if retry < 3 else "ESCALATE_NODE"


def _route_after_approval(state: ResolutionState) -> str:
    if state.get("approval_status") == "approved":
        return "EXECUTION_NODE"
    return "APPROVAL_NODE"


# ─────────────────────────────────────────────────────────────────────────────
# Graph factory
# ─────────────────────────────────────────────────────────────────────────────

def create_resolution_graph(checkpointer=None):
    g = StateGraph(ResolutionState)

    g.add_node("ISSUE_FETCH_NODE",        ISSUE_FETCH_NODE)
    g.add_node("PLANNER_NODE",            PLANNER_NODE)
    g.add_node("GENERATOR_NODE",          GENERATOR_NODE)
    g.add_node("HUMAN_INPUT_GATE_NODE",   HUMAN_INPUT_GATE_NODE)
    g.add_node("COMPILER_NODE",           COMPILER_NODE)
    g.add_node("VALIDATOR_NODE",          VALIDATOR_NODE)
    g.add_node("FIX_NODE",                FIX_NODE)
    g.add_node("APPROVAL_NODE",           APPROVAL_NODE)
    g.add_node("EXECUTION_NODE",          EXECUTION_NODE)
    g.add_node("GITLAB_PIPELINE_NODE",    GITLAB_PIPELINE_NODE)
    g.add_node("AIRFLOW_DEPLOY_NODE",     AIRFLOW_DEPLOY_NODE)
    g.add_node("AIRFLOW_MONITOR_NODE",    AIRFLOW_MONITOR_NODE)
    g.add_node("UPDATE_ISSUE_NODE",       UPDATE_ISSUE_NODE)
    g.add_node("STORE_PATTERN_NODE",      STORE_PATTERN_NODE)
    g.add_node("ESCALATE_NODE",           ESCALATE_NODE)

    g.set_entry_point("ISSUE_FETCH_NODE")
    g.add_edge("ISSUE_FETCH_NODE",      "PLANNER_NODE")
    g.add_edge("PLANNER_NODE",          "GENERATOR_NODE")
    g.add_edge("GENERATOR_NODE",        "HUMAN_INPUT_GATE_NODE")
    g.add_conditional_edges(
        "HUMAN_INPUT_GATE_NODE", _route_after_human_input_gate,
        {"COMPILER_NODE": "COMPILER_NODE", END: END},
    )
    g.add_edge("COMPILER_NODE",    "VALIDATOR_NODE")

    g.add_conditional_edges(
        "VALIDATOR_NODE", _route_after_validator,
        {"APPROVAL_NODE": "APPROVAL_NODE", "EXECUTION_NODE": "EXECUTION_NODE",
         "FIX_NODE": "FIX_NODE", "ESCALATE_NODE": "ESCALATE_NODE"},
    )
    g.add_conditional_edges(
        "FIX_NODE", _route_after_fix,
        {"COMPILER_NODE": "COMPILER_NODE"},
    )
    g.add_conditional_edges(
        "APPROVAL_NODE", _route_after_approval,
        {"EXECUTION_NODE": "EXECUTION_NODE", "APPROVAL_NODE": "APPROVAL_NODE"},
    )

    # CI → Airflow deploy → Airflow monitor
    g.add_edge("EXECUTION_NODE", "GITLAB_PIPELINE_NODE")
    g.add_conditional_edges(
        "GITLAB_PIPELINE_NODE", _route_after_gitlab_pipeline,
        {"AIRFLOW_DEPLOY_NODE": "AIRFLOW_DEPLOY_NODE",
         "FIX_NODE": "FIX_NODE", "ESCALATE_NODE": "ESCALATE_NODE"},
    )
    g.add_edge("AIRFLOW_DEPLOY_NODE", "AIRFLOW_MONITOR_NODE")
    g.add_conditional_edges(
        "AIRFLOW_MONITOR_NODE", _route_after_airflow_monitor,
        {"UPDATE_ISSUE_NODE": "UPDATE_ISSUE_NODE",
         "FIX_NODE": "FIX_NODE", "ESCALATE_NODE": "ESCALATE_NODE"},
    )

    g.add_edge("UPDATE_ISSUE_NODE", "STORE_PATTERN_NODE")
    g.add_edge("STORE_PATTERN_NODE", END)
    g.add_edge("ESCALATE_NODE",     END)

    cp = checkpointer or MemorySaver()
    return g.compile(checkpointer=cp, interrupt_before=["APPROVAL_NODE"])
