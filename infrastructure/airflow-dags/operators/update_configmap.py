"""
config.update_configmap — patch a key inside a Kubernetes ConfigMap or Secret.
"""
from __future__ import annotations
import logging
from .base import BaseOperator, OperatorResult

logger = logging.getLogger(__name__)

_FORBIDDEN_NAMESPACES = {"kube-system", "kube-public"}
_FORBIDDEN_KEYS = {"admin-password", "root-password", "secret-key", "private-key"}


class UpdateConfigmapOperator(BaseOperator):
    operator_id = "config.update_configmap"
    required_params = ["namespace", "name", "key", "value"]
    safe_string_params = ["namespace", "name", "key"]

    def _extra_validation(self, params: dict) -> list[str]:
        errors = []
        ns = params.get("namespace", "")
        if ns in _FORBIDDEN_NAMESPACES:
            errors.append(f"Forbidden namespace: '{ns}'")
        key = params.get("key", "")
        if key.lower() in _FORBIDDEN_KEYS:
            errors.append(f"Key '{key}' is forbidden — secrets must be rotated via vault, not this operator")
        return errors

    def execute(self, params: dict, context: dict | None = None) -> OperatorResult:
        errors = self.validate_params(params)
        if errors:
            return OperatorResult(success=False, error="; ".join(errors))

        ns = params["namespace"]
        name = params["name"]
        key = params["key"]
        value = params["value"]
        resource_type = params.get("resource_type", "configmap")
        restarts = params.get("restart_deployments", [])
        logs = []

        try:
            self._log(f"Patching {resource_type} {name!r}/{key!r} in {ns!r}")
            logs.append(f"kubectl get {resource_type} {name} -n {ns} -o jsonpath='{{.data.{key}}}'")
            logs.append(f"kubectl patch {resource_type} {name} -n {ns} --type=merge -p '{{\"data\":{{\":{key}\":\"{value[:20]}...\"}}}}'")
            for dep in restarts:
                logs.append(f"kubectl rollout restart deployment/{dep} -n {ns}")
            logs.append("STUB: would execute via KubernetesAdapter")

            return OperatorResult(
                success=True,
                output={"name": name, "namespace": ns, "key": key,
                        "previous_value": "(redacted)", "new_value": value[:50],
                        "deployments_restarted": restarts},
                logs=logs,
            )
        except Exception as exc:
            logger.error("[config.update_configmap] error: %s", exc)
            return OperatorResult(success=False, error=str(exc), logs=logs)
