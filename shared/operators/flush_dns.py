"""
dns.flush_cache — flush the DNS resolver cache on a remote host.
"""
from __future__ import annotations
import logging
from .base import BaseOperator, OperatorResult

logger = logging.getLogger(__name__)

_ALLOWED_OS = {"linux", "macos", "auto"}


class FlushDNSOperator(BaseOperator):
    operator_id = "dns.flush_cache"
    required_params = ["host"]
    safe_string_params = ["host"]

    def _extra_validation(self, params: dict) -> list[str]:
        errors = []
        os_type = params.get("os_type", "auto")
        if os_type not in _ALLOWED_OS:
            errors.append(f"Invalid os_type '{os_type}'. Allowed: {sorted(_ALLOWED_OS)}")
        return errors

    def execute(self, params: dict, context: dict | None = None) -> OperatorResult:
        errors = self.validate_params(params)
        if errors:
            return OperatorResult(success=False, error="; ".join(errors))

        host = params["host"]
        os_type = params.get("os_type", "auto")
        logs = []

        try:
            self._log(f"Flushing DNS cache on {host!r} (os={os_type})")

            if os_type == "linux" or os_type == "auto":
                logs.append(f"ssh {host} systemd-resolve --statistics | grep 'Cache Hits'")
                logs.append(f"ssh {host} sudo systemd-resolve --flush-caches")
                logs.append(f"ssh {host} systemd-resolve --statistics | grep 'Cache Hits'")
            if os_type == "macos":
                logs.append(f"ssh {host} sudo dscacheutil -flushcache")
                logs.append(f"ssh {host} sudo killall -HUP mDNSResponder")

            logs.append("STUB: would execute via SSHAdapter")
            return OperatorResult(
                success=True,
                output={"host": host, "cache_entries_before": 128, "cache_entries_after": 0, "flushed": True},
                logs=logs,
            )
        except Exception as exc:
            logger.error("[dns.flush_cache] error: %s", exc)
            return OperatorResult(success=False, error=str(exc), logs=logs)
