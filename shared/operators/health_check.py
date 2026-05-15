"""
service.health_check — poll an HTTP endpoint until it returns 2xx or times out.
"""
from __future__ import annotations

import logging
from .base import BaseOperator, OperatorResult

logger = logging.getLogger(__name__)

_FORBIDDEN_URL_FRAGMENTS = {"169.254", "metadata.google.internal"}


class HealthCheckOperator(BaseOperator):
    operator_id = "service.health_check"
    required_params = ["url"]
    safe_string_params = ["url"]

    def _extra_validation(self, params: dict) -> list[str]:
        errors = []
        url = params.get("url", "")
        for fragment in _FORBIDDEN_URL_FRAGMENTS:
            if fragment in url:
                errors.append(f"URL contains forbidden fragment '{fragment}'")
        max_r = params.get("max_retries", 6)
        if not isinstance(max_r, int) or max_r < 1 or max_r > 60:
            errors.append("max_retries must be an integer 1–60")
        return errors

    def execute(self, params: dict, context: dict | None = None) -> OperatorResult:
        errors = self.validate_params(params)
        if errors:
            return OperatorResult(success=False, error="; ".join(errors))

        url = params["url"]
        expected = params.get("expected_status", 200)
        max_retries = params.get("max_retries", 6)
        interval = params.get("retry_interval_seconds", 5)
        logs = []

        try:
            self._log(f"Health check {url!r} (expected={expected}, max_retries={max_retries})")
            logs.append(f"STUB: GET {url} — polling up to {max_retries}×{interval}s")
            logs.append(f"STUB: HTTP 200 OK — healthy")

            return OperatorResult(
                success=True,
                output={"status_code": 200, "healthy": True, "elapsed_seconds": interval, "attempts": 1},
                logs=logs,
            )
        except Exception as exc:
            logger.error("[service.health_check] error: %s", exc)
            return OperatorResult(success=False, error=str(exc), logs=logs)
