"""
ssh.restart_service — restart a systemd service on a remote host via SSH.
In production this calls the SSH adapter; in stub mode it echo-logs only.
"""
from __future__ import annotations

import logging
from .base import BaseOperator, OperatorResult

logger = logging.getLogger(__name__)

_FORBIDDEN_SERVICES = {"sshd", "network", "firewalld", "systemd", "init"}


class RestartServiceOperator(BaseOperator):
    operator_id = "ssh.restart_service"
    required_params = ["host", "service_name"]
    safe_string_params = ["host", "service_name"]

    def _extra_validation(self, params: dict) -> list[str]:
        errors = []
        svc = params.get("service_name", "")
        if svc.lower() in _FORBIDDEN_SERVICES:
            errors.append(
                f"Forbidden service: '{svc}' cannot be restarted via automation"
            )
        return errors

    def execute(self, params: dict, context: dict | None = None) -> OperatorResult:
        errors = self.validate_params(params)
        if errors:
            return OperatorResult(success=False, error="; ".join(errors))

        host = params["host"]
        service = params["service_name"]
        timeout = params.get("timeout", 30)
        logs = []

        try:
            self._log(f"Restarting {service!r} on {host!r} (timeout={timeout}s)")
            logs.append(f"ssh {host} sudo systemctl restart {service}")
            logs.append(f"ssh {host} sudo systemctl is-active {service}")

            # Real SSH execution would happen here via paramiko / the SSH adapter.
            # This stub returns a success result so the workflow can be exercised end-to-end.
            logs.append("STUB: would execute via SSHAdapter — marking success")

            return OperatorResult(
                success=True,
                output={"host": host, "service": service, "exit_code": 0, "stdout": "active"},
                logs=logs,
            )
        except Exception as exc:
            logger.error("[ssh.restart_service] unexpected error: %s", exc)
            return OperatorResult(success=False, error=str(exc), logs=logs)
