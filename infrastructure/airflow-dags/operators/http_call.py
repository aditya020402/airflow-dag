"""
http.call_endpoint — HTTP request to an internal service endpoint.
"""
from __future__ import annotations

import logging
import urllib.parse
from .base import BaseOperator, OperatorResult

logger = logging.getLogger(__name__)

_ALLOWED_METHODS = {"GET", "POST", "PUT", "DELETE"}
_FORBIDDEN_URL_FRAGMENTS = {"localhost", "127.0.0.1", "169.254", "10.0.0.1", "metadata.google.internal"}


class HttpCallOperator(BaseOperator):
    operator_id = "http.call_endpoint"
    required_params = ["url", "method"]
    safe_string_params = ["url"]

    def _extra_validation(self, params: dict) -> list[str]:
        errors = []
        method = params.get("method", "").upper()
        if method not in _ALLOWED_METHODS:
            errors.append(f"Unsupported HTTP method '{method}'. Allowed: {sorted(_ALLOWED_METHODS)}")
        url = params.get("url", "")
        for fragment in _FORBIDDEN_URL_FRAGMENTS:
            if fragment in url:
                errors.append(f"URL contains forbidden fragment '{fragment}'")
        return errors

    def execute(self, params: dict, context: dict | None = None) -> OperatorResult:
        errors = self.validate_params(params)
        if errors:
            return OperatorResult(success=False, error="; ".join(errors))

        url = params["url"]
        method = params["method"].upper()
        headers = params.get("headers", {})
        body = params.get("body", {})
        timeout = params.get("timeout_seconds", 30)
        logs = []

        try:
            self._log(f"{method} {url}")
            logs.append(f"STUB: {method} {url} (timeout={timeout}s)")
            logs.append("STUB: would execute via httpx — returning mock 200")

            return OperatorResult(
                success=True,
                output={
                    "status_code": 200,
                    "response_body": '{"status":"ok"}',
                    "response_json": {"status": "ok"},
                    "elapsed_ms": 42,
                },
                logs=logs,
            )
        except Exception as exc:
            logger.error("[http.call_endpoint] error: %s", exc)
            return OperatorResult(success=False, error=str(exc), logs=logs)
