"""
alert_executor — static, single Airflow DAG for executing YAML resolution plans.

This DAG never changes.  Resolution logic lives in the YAML plan stored on S3.
To resolve an alert, trigger this DAG with:

  conf = {
      "s3_bucket":   "<bucket>",
      "s3_key":      "alerts/2026-04-27/resolution_42_abc12345.yaml",
      "issue_id":    "42",
      "alert_id":    "da38f055-...",   # optional
      "retry_count": 0,                # optional, for logging
  }

The DAG:
  1. Fetches the YAML plan from S3
  2. Validates it against the operator whitelist
  3. Executes each step in dependency order via the typed OPERATOR_REGISTRY
  4. Logs every step result — success or failure — as structured output

Security guarantees:
  - No eval, no dynamic imports, no arbitrary shell
  - Only operators in OPERATOR_REGISTRY can execute
  - Parameters are validated before execution
  - Step failures do not silently continue — they mark the task failed
"""
from __future__ import annotations

import json
import logging
import sys
import os
from datetime import datetime, timezone

from airflow import DAG
from airflow.operators.python import PythonOperator

# Make the operators package importable from the DAG file location.
# Airflow adds the dags/ folder to sys.path; operators/ sits alongside it.
_DAG_DIR = os.path.dirname(os.path.abspath(__file__))
if _DAG_DIR not in sys.path:
    sys.path.insert(0, _DAG_DIR)

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# DAG definition
# ─────────────────────────────────────────────────────────────────────────────

with DAG(
    dag_id="alert_executor",
    description="Static executor for YAML resolution plans fetched from S3.",
    start_date=datetime(2025, 1, 1, tzinfo=timezone.utc),
    schedule=None,               # triggered by the AI backend only
    max_active_runs=10,          # allow parallel alert resolutions
    catchup=False,
    tags=["alert-resolution", "static", "yaml-executor"],
    default_args={
        "retries": 1,
        "retry_delay": __import__("datetime").timedelta(seconds=30),
    },
) as dag:

    # ── Task 1: fetch YAML from S3 and validate ───────────────────────────────

    def fetch_and_validate(**context) -> dict:
        """
        Download the YAML plan from S3, parse it, and validate the operator
        whitelist.  Returns the parsed plan dict via XCom.
        Fails the task (raises) if any validation error is found.
        """
        import yaml

        conf = context["dag_run"].conf or {}
        s3_bucket = conf.get("s3_bucket")
        s3_key    = conf.get("s3_key")

        if not s3_bucket or not s3_key:
            raise ValueError(
                f"dag_run.conf must contain 's3_bucket' and 's3_key'. Got: {conf}"
            )

        logger.info("Fetching resolution plan: s3://%s/%s", s3_bucket, s3_key)

        # Fetch from S3 using boto3 — no Airflow Amazon provider required.
        # Credentials come from standard AWS env vars (AWS_ACCESS_KEY_ID etc.)
        # or an IAM instance/pod role; no Airflow connection object needed.
        import boto3
        from botocore.exceptions import ClientError

        s3_kwargs: dict = {}
        endpoint_url = conf.get("s3_endpoint_url") or ""
        if endpoint_url:
            s3_kwargs["endpoint_url"] = endpoint_url

        s3 = boto3.client("s3", **s3_kwargs)
        try:
            response = s3.get_object(Bucket=s3_bucket, Key=s3_key)
            yaml_content = response["Body"].read().decode("utf-8")
        except ClientError as exc:
            raise RuntimeError(
                f"Failed to fetch s3://{s3_bucket}/{s3_key}: {exc}"
            ) from exc

        if not yaml_content:
            raise RuntimeError(f"Empty object: s3://{s3_bucket}/{s3_key}")

        # Parse YAML
        try:
            plan = yaml.safe_load(yaml_content)
        except yaml.YAMLError as exc:
            raise RuntimeError(f"YAML parse error: {exc}") from exc

        if not isinstance(plan, dict):
            raise TypeError("Resolution plan root must be a YAML mapping")

        # Validate required fields
        for field in ("id", "version", "steps"):
            if field not in plan:
                raise ValueError(f"Plan missing required field: '{field}'")
        if plan["version"] != 1:
            raise ValueError(f"Unsupported plan version: {plan['version']} (expected 1)")
        if not plan["steps"]:
            raise ValueError("Plan has no steps")

        # Validate operator whitelist
        from operators.registry import ALLOWED_OPERATORS
        unknown = []
        for step in plan["steps"]:
            op = step.get("operator", "")
            if op not in ALLOWED_OPERATORS:
                unknown.append(f"step '{step.get('id', '?')}': unknown operator '{op}'")
        if unknown:
            raise ValueError(
                "Operator whitelist violations:\n" + "\n".join(f"  - {e}" for e in unknown)
            )

        logger.info(
            "Plan validated: id=%s version=%s steps=%d",
            plan["id"], plan["version"], len(plan["steps"]),
        )
        return plan

    validate_task = PythonOperator(
        task_id="fetch_and_validate",
        python_callable=fetch_and_validate,
    )

    # ── Task 2: execute steps in dependency order ─────────────────────────────

    def execute_plan(**context) -> dict:
        """
        Execute each step in the resolution plan in topological order.

        Steps with no depends_on run first (in declaration order).
        Steps with depends_on run after their dependencies complete.
        Execution uses the typed OPERATOR_REGISTRY — no eval, no shell injection.
        """
        plan: dict = context["ti"].xcom_pull(task_ids="fetch_and_validate")
        if not plan:
            raise RuntimeError("fetch_and_validate returned no plan data")

        from operators.registry import OPERATOR_REGISTRY

        conf        = context["dag_run"].conf or {}
        alert_id    = conf.get("alert_id")
        issue_id    = conf.get("issue_id")
        retry_count = conf.get("retry_count", 0)

        steps       = plan["steps"]
        step_index  = {s["id"]: s for s in steps}
        results: dict[str, dict] = {}
        failed: list[str] = []

        def _topo_sort(steps: list[dict]) -> list[dict]:
            """Kahn's algorithm — topological sort respecting depends_on."""
            in_degree = {s["id"]: 0 for s in steps}
            adjacency: dict[str, list[str]] = {s["id"]: [] for s in steps}

            for step in steps:
                for dep in step.get("depends_on", []):
                    adjacency[dep].append(step["id"])
                    in_degree[step["id"]] += 1

            queue = [sid for sid, deg in in_degree.items() if deg == 0]
            order: list[str] = []
            while queue:
                node = queue.pop(0)
                order.append(node)
                for neighbor in adjacency[node]:
                    in_degree[neighbor] -= 1
                    if in_degree[neighbor] == 0:
                        queue.append(neighbor)

            if len(order) != len(steps):
                raise RuntimeError("Cycle detected in step dependency graph")
            return [step_index[sid] for sid in order]

        ordered_steps = _topo_sort(steps)

        logger.info(
            "Executing plan '%s' — %d steps (alert=%s issue=%s retry=%s)",
            plan["id"], len(ordered_steps), alert_id, issue_id, retry_count,
        )

        for step in ordered_steps:
            step_id  = step["id"]
            op_id    = step["operator"]
            params   = step.get("params", {})
            timeout  = step.get("timeout", 300)
            retries  = step.get("retry", 1)

            # Skip steps whose dependencies failed
            blocking_failures = [
                dep for dep in step.get("depends_on", [])
                if dep in failed
            ]
            if blocking_failures:
                logger.warning(
                    "Skipping step '%s' — dependency failed: %s",
                    step_id, blocking_failures,
                )
                results[step_id] = {
                    "skipped": True,
                    "reason": f"dependency failed: {blocking_failures}",
                }
                failed.append(step_id)
                continue

            operator = OPERATOR_REGISTRY.get(op_id)
            if not operator:
                msg = f"Operator '{op_id}' not found in registry (step '{step_id}')"
                logger.error(msg)
                results[step_id] = {"success": False, "error": msg}
                failed.append(step_id)
                continue

            ctx = {
                "plan_id":     plan["id"],
                "step_id":     step_id,
                "alert_id":    alert_id,
                "issue_id":    issue_id,
                "retry_count": retry_count,
            }

            attempt_result = None
            for attempt in range(max(1, retries)):
                logger.info(
                    "Executing step '%s' operator='%s' attempt=%d/%d params=%s",
                    step_id, op_id, attempt + 1, retries, json.dumps(params)[:200],
                )
                attempt_result = operator.execute(params, context=ctx)

                if attempt_result.success:
                    break
                logger.warning(
                    "Step '%s' attempt %d/%d failed: %s",
                    step_id, attempt + 1, retries, attempt_result.error,
                )

            result = attempt_result
            results[step_id] = {
                "success": result.success,
                "output": result.output,
                "error": result.error,
                "logs": result.logs[-20:],   # cap stored logs to last 20 lines
            }

            if result.success:
                logger.info("Step '%s' completed successfully: %s", step_id, result.output)
            else:
                logger.error("Step '%s' FAILED after %d attempt(s): %s", step_id, retries, result.error)
                failed.append(step_id)

        # Surface failures as a task failure so Airflow marks the run 'failed'
        if failed:
            raise RuntimeError(
                f"Resolution plan '{plan['id']}' had {len(failed)} failed step(s): {failed}\n"
                + "\n".join(
                    f"  {sid}: {results[sid].get('error')}"
                    for sid in failed
                    if not results[sid].get("skipped")
                )
            )

        logger.info(
            "Resolution plan '%s' completed successfully (%d steps)",
            plan["id"], len(ordered_steps),
        )
        return {"plan_id": plan["id"], "results": results}

    execute_task = PythonOperator(
        task_id="execute_plan",
        python_callable=execute_plan,
    )

    # ── Dependency chain ──────────────────────────────────────────────────────
    validate_task >> execute_task
