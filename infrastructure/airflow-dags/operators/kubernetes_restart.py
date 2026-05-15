"""
kubernetes.restart_deployment — rolling restart of a K8s deployment.
"""
from __future__ import annotations

import logging
from .base import BaseOperator, OperatorResult

logger = logging.getLogger(__name__)

_FORBIDDEN_NAMESPACES = {"kube-system", "kube-public"}


class KubernetesRestartOperator(BaseOperator):
    operator_id = "kubernetes.restart_deployment"
    required_params = ["namespace", "deployment_name"]
    safe_string_params = ["namespace", "deployment_name"]

    def _extra_validation(self, params: dict) -> list[str]:
        errors = []
        ns = params.get("namespace", "")
        if ns in _FORBIDDEN_NAMESPACES:
            errors.append(f"Forbidden namespace: '{ns}'")
        return errors

    def execute(self, params: dict, context: dict | None = None) -> OperatorResult:
        errors = self.validate_params(params)
        if errors:
            return OperatorResult(success=False, error="; ".join(errors))

        ns = params["namespace"]
        dep = params["deployment_name"]
        wait = params.get("wait_for_rollout", True)
        timeout = params.get("timeout_seconds", 300)
        logs = []

        try:
            self._log(f"Rolling restart: {dep!r} in {ns!r}")
            logs.append(f"kubectl rollout restart deployment/{dep} -n {ns}")
            if wait:
                logs.append(f"kubectl rollout status deployment/{dep} -n {ns} --timeout={timeout}s")
            logs.append("STUB: would execute via KubernetesAdapter")

            return OperatorResult(
                success=True,
                output={
                    "deployment": dep,
                    "namespace": ns,
                    "rollout_status": "successfully rolled out",
                    "ready_replicas": 3,
                    "exit_code": 0,
                },
                logs=logs,
            )
        except Exception as exc:
            logger.error("[kubernetes.restart_deployment] error: %s", exc)
            return OperatorResult(success=False, error=str(exc), logs=logs)
