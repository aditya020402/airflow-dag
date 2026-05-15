"""
kubernetes.scale_deployment — scale a K8s deployment to N replicas.
"""
from __future__ import annotations

import logging
from .base import BaseOperator, OperatorResult

logger = logging.getLogger(__name__)

_FORBIDDEN_NAMESPACES = {"kube-system", "kube-public"}
_MAX_REPLICAS = 50


class KubernetesScaleOperator(BaseOperator):
    operator_id = "kubernetes.scale_deployment"
    required_params = ["namespace", "deployment_name", "replicas"]
    safe_string_params = ["namespace", "deployment_name"]

    def _extra_validation(self, params: dict) -> list[str]:
        errors = []
        ns = params.get("namespace", "")
        if ns in _FORBIDDEN_NAMESPACES:
            errors.append(f"Forbidden namespace: '{ns}'")
        replicas = params.get("replicas")
        if not isinstance(replicas, int) or replicas < 0 or replicas > _MAX_REPLICAS:
            errors.append(f"replicas must be an integer 0–{_MAX_REPLICAS}")
        return errors

    def execute(self, params: dict, context: dict | None = None) -> OperatorResult:
        errors = self.validate_params(params)
        if errors:
            return OperatorResult(success=False, error="; ".join(errors))

        ns = params["namespace"]
        dep = params["deployment_name"]
        replicas = params["replicas"]
        wait = params.get("wait_for_rollout", True)
        timeout = params.get("timeout_seconds", 120)
        logs = []

        try:
            self._log(f"Scaling {dep!r} in {ns!r} to {replicas} replicas")
            logs.append(f"kubectl scale deployment/{dep} -n {ns} --replicas={replicas}")
            if wait:
                logs.append(f"kubectl rollout status deployment/{dep} -n {ns} --timeout={timeout}s")
            logs.append("STUB: would execute via KubernetesAdapter")

            return OperatorResult(
                success=True,
                output={
                    "deployment": dep,
                    "namespace": ns,
                    "previous_replicas": 1,
                    "current_replicas": replicas,
                    "ready_replicas": replicas,
                },
                logs=logs,
            )
        except Exception as exc:
            logger.error("[kubernetes.scale_deployment] error: %s", exc)
            return OperatorResult(success=False, error=str(exc), logs=logs)
