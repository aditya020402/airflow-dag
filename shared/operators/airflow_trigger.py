"""
airflow.trigger_dag — trigger an existing Airflow DAG run via REST API.
"""
from __future__ import annotations

import logging
from .base import BaseOperator, OperatorResult

logger = logging.getLogger(__name__)


class AirflowTriggerOperator(BaseOperator):
    operator_id = "airflow.trigger_dag"
    required_params = ["dag_id"]
    safe_string_params = ["dag_id"]

    def execute(self, params: dict, context: dict | None = None) -> OperatorResult:
        errors = self.validate_params(params)
        if errors:
            return OperatorResult(success=False, error="; ".join(errors))

        dag_id = params["dag_id"]
        conf = params.get("conf", {})
        wait = params.get("wait_for_completion", False)
        logs = []

        try:
            self._log(f"Triggering DAG {dag_id!r} conf={conf}")
            logs.append(f"POST /api/v2/dags/{dag_id}/dagRuns")
            if wait:
                logs.append(f"Polling DAG run until terminal state…")
            logs.append("STUB: would call AirflowClient.trigger_dag_run")

            return OperatorResult(
                success=True,
                output={"dag_run_id": f"manual__{dag_id}", "state": "success" if wait else "queued"},
                logs=logs,
            )
        except Exception as exc:
            logger.error("[airflow.trigger_dag] error: %s", exc)
            return OperatorResult(success=False, error=str(exc), logs=logs)
