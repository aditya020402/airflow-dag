"""
cache.flush_redis — pattern-based Redis key deletion (never FLUSHALL).
"""
from __future__ import annotations

import logging
from .base import BaseOperator, OperatorResult

logger = logging.getLogger(__name__)


class FlushRedisOperator(BaseOperator):
    operator_id = "cache.flush_redis"
    required_params = ["host"]
    safe_string_params = ["host", "key_pattern"]

    def _extra_validation(self, params: dict) -> list[str]:
        errors = []
        db = params.get("db", 0)
        if not isinstance(db, int) or db < 0 or db > 15:
            errors.append("db must be an integer 0–15")
        pattern = params.get("key_pattern", "")
        if pattern == "*" and not params.get("dry_run", True):
            errors.append("Flushing all keys (pattern='*') requires dry_run=true first")
        return errors

    def execute(self, params: dict, context: dict | None = None) -> OperatorResult:
        errors = self.validate_params(params)
        if errors:
            return OperatorResult(success=False, error="; ".join(errors))

        host = params["host"]
        port = params.get("port", 6379)
        db = params.get("db", 0)
        pattern = params.get("key_pattern", "*")
        dry_run = params.get("dry_run", True)
        logs = []

        try:
            self._log(f"Redis {host}:{port}/{db} SCAN pattern={pattern!r} dry_run={dry_run}")
            logs.append(f"STUB: redis-cli -h {host} -p {port} -n {db} SCAN 0 MATCH '{pattern}'")
            if not dry_run:
                logs.append("STUB: deleting matched keys via pipeline")

            return OperatorResult(
                success=True,
                output={"keys_deleted": 0, "dry_run": dry_run, "pattern": pattern},
                logs=logs,
            )
        except Exception as exc:
            logger.error("[cache.flush_redis] error: %s", exc)
            return OperatorResult(success=False, error=str(exc), logs=logs)
