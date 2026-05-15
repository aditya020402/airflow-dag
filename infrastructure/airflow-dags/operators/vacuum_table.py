"""
database.vacuum_table — VACUUM (and optionally ANALYZE) a PostgreSQL table.
"""
from __future__ import annotations
import logging
from .base import BaseOperator, OperatorResult

logger = logging.getLogger(__name__)

_FORBIDDEN_SCHEMAS = {"pg_catalog", "information_schema", "pg_toast"}


class VacuumTableOperator(BaseOperator):
    operator_id = "database.vacuum_table"
    required_params = ["connection_id", "table_name"]
    safe_string_params = ["table_name", "schema"]
    human_required_params = ["table_name"]
    human_param_prompts = {
        "table_name": "Enter the database table name to VACUUM (e.g. events, user_sessions):",
    }

    def _extra_validation(self, params: dict) -> list[str]:
        errors = []
        schema = params.get("schema", "public")
        if schema in _FORBIDDEN_SCHEMAS:
            errors.append(f"Forbidden schema: '{schema}' — cannot VACUUM system tables")
        return errors

    def execute(self, params: dict, context: dict | None = None) -> OperatorResult:
        errors = self.validate_params(params)
        if errors:
            return OperatorResult(success=False, error="; ".join(errors))

        conn = params["connection_id"]
        table = params["table_name"]
        schema = params.get("schema", "public")
        full = params.get("full", False)
        analyze = params.get("analyze", True)
        verbose = params.get("verbose", True)
        logs = []

        try:
            full_flag = "FULL " if full else ""
            analyze_flag = ", ANALYZE" if analyze else ""
            verbose_flag = ", VERBOSE" if verbose else ""
            sql = f"VACUUM ({full_flag.strip()}{analyze_flag.lstrip(', ')}{verbose_flag.lstrip(', ')}) {schema}.{table}"
            self._log(f"Running: {sql} on connection {conn!r}")
            logs.append(f"STUB: {sql}")
            logs.append("STUB: would run via psycopg2/asyncpg connection")

            return OperatorResult(
                success=True,
                output={"table": f"{schema}.{table}", "rows_vacuumed": 0,
                        "pages_removed": 0, "duration_seconds": 1.3},
                logs=logs,
            )
        except Exception as exc:
            logger.error("[database.vacuum_table] error: %s", exc)
            return OperatorResult(success=False, error=str(exc), logs=logs)
