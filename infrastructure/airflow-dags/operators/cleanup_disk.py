"""
disk.cleanup_disk — remove old files on a remote host to free disk space.
"""
from __future__ import annotations

import logging
from .base import BaseOperator, OperatorResult

logger = logging.getLogger(__name__)

_FORBIDDEN_PATHS = {"/", "/etc", "/usr", "/bin", "/sbin", "/boot", "/sys", "/proc"}


class CleanupDiskOperator(BaseOperator):
    operator_id = "disk.cleanup_disk"
    required_params = ["host", "path", "older_than_days"]
    safe_string_params = ["host", "path", "file_pattern"]

    def _extra_validation(self, params: dict) -> list[str]:
        errors = []
        path = params.get("path", "")
        if path in _FORBIDDEN_PATHS:
            errors.append(f"Forbidden cleanup path: '{path}'")
        age = params.get("older_than_days", 1)
        if not isinstance(age, int) or age < 1 or age > 365:
            errors.append("older_than_days must be an integer between 1 and 365")
        return errors

    def execute(self, params: dict, context: dict | None = None) -> OperatorResult:
        errors = self.validate_params(params)
        if errors:
            return OperatorResult(success=False, error="; ".join(errors))

        host = params["host"]
        path = params["path"]
        age = params["older_than_days"]
        pattern = params.get("file_pattern", "*")
        dry_run = params.get("dry_run", True)
        logs = []

        try:
            self._log(f"Cleaning {path!r} on {host!r}: files older than {age}d (dry_run={dry_run})")
            find_cmd = f"find {path} -name '{pattern}' -mtime +{age} -type f"
            logs.append(f"[dry-run] {find_cmd}")

            if not dry_run:
                logs.append(f"[exec] {find_cmd} -delete")
                logs.append("STUB: deletion would run via SSHAdapter")

            return OperatorResult(
                success=True,
                output={"host": host, "path": path, "dry_run": dry_run, "files_found": 0, "bytes_freed": 0},
                logs=logs,
            )
        except Exception as exc:
            logger.error("[disk.cleanup_disk] error: %s", exc)
            return OperatorResult(success=False, error=str(exc), logs=logs)
