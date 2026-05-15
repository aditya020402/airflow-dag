"""
log.cleanup — delete old log files on a remote host (dry-run first).
"""
from __future__ import annotations

import logging
from .base import BaseOperator, OperatorResult

logger = logging.getLogger(__name__)

_FORBIDDEN_PATHS = {"/", "/etc", "/usr", "/bin", "/sbin"}


class LogCleanupOperator(BaseOperator):
    operator_id = "log.cleanup"
    required_params = ["host", "log_path", "older_than_days"]
    safe_string_params = ["host", "log_path", "file_pattern"]

    def _extra_validation(self, params: dict) -> list[str]:
        errors = []
        path = params.get("log_path", "")
        if path in _FORBIDDEN_PATHS:
            errors.append(f"Forbidden log path: '{path}'")
        age = params.get("older_than_days", 1)
        if not isinstance(age, int) or age < 1 or age > 90:
            errors.append("older_than_days must be an integer 1–90")
        return errors

    def execute(self, params: dict, context: dict | None = None) -> OperatorResult:
        errors = self.validate_params(params)
        if errors:
            return OperatorResult(success=False, error="; ".join(errors))

        host = params["host"]
        path = params["log_path"]
        age = params["older_than_days"]
        pattern = params.get("file_pattern", "*.log")
        dry_run = params.get("dry_run", True)
        logs = []

        try:
            self._log(f"Log cleanup {path!r} on {host!r}: pattern={pattern} age={age}d dry_run={dry_run}")
            find_cmd = f"find {path} -name '{pattern}' -mtime +{age} -type f"
            logs.append(f"[dry-run] {find_cmd}")
            if not dry_run:
                logs.append(f"[exec] {find_cmd} -delete")
            logs.append("STUB: would execute via SSHAdapter")

            return OperatorResult(
                success=True,
                output={"files_found": 0, "files_deleted": 0, "bytes_freed": 0, "stdout": ""},
                logs=logs,
            )
        except Exception as exc:
            logger.error("[log.cleanup] error: %s", exc)
            return OperatorResult(success=False, error=str(exc), logs=logs)
