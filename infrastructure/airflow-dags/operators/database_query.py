"""
database.run_query — execute a read-only SQL query.
"""
from __future__ import annotations

import logging
from .base import BaseOperator, OperatorResult

logger = logging.getLogger(__name__)

_FORBIDDEN_KEYWORDS = {"DROP", "DELETE", "TRUNCATE", "ALTER", "INSERT", "UPDATE", "GRANT", "REVOKE"}


class DatabaseQueryOperator(BaseOperator):
    operator_id = "database.run_query"
    required_params = ["connection_id", "sql"]

    def _extra_validation(self, params: dict) -> list[str]:
        errors = []
        sql = params.get("sql", "").upper()
        for kw in _FORBIDDEN_KEYWORDS:
            if kw in sql.split():
                errors.append(f"Forbidden SQL keyword detected: '{kw}'")
        return errors

    def execute(self, params: dict, context: dict | None = None) -> OperatorResult:
        errors = self.validate_params(params)
        if errors:
            return OperatorResult(success=False, error="; ".join(errors))

        conn_id = params["connection_id"]
        sql = params["sql"]
        logs = []

        try:
            self._log(f"Running query on {conn_id!r}: {sql[:80]}")
            logs.append(f"STUB: execute SQL on connection '{conn_id}'")
            logs.append(f"STUB: {sql[:200]}")

            return OperatorResult(
                success=True,
                output={"rows": [], "row_count": 0, "columns": []},
                logs=logs,
            )
        except Exception as exc:
            logger.error("[database.run_query] error: %s", exc)
            return OperatorResult(success=False, error=str(exc), logs=logs)
