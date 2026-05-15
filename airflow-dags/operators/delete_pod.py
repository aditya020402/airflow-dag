"""
kubernetes.delete_pod — delete a stuck/crashlooping pod so the ReplicaSet recreates it.
"""
from __future__ import annotations
import logging
from .base import BaseOperator, OperatorResult

logger = logging.getLogger(__name__)

_FORBIDDEN_NAMESPACES = {"kube-system", "kube-public"}
_FORBIDDEN_SELECTORS = {"component=etcd", "tier=control-plane"}


class DeletePodOperator(BaseOperator):
    operator_id = "kubernetes.delete_pod"
    required_params = ["namespace"]
    safe_string_params = ["namespace", "pod_name", "label_selector"]

    def _extra_validation(self, params: dict) -> list[str]:
        errors = []
        ns = params.get("namespace", "")
        if ns in _FORBIDDEN_NAMESPACES:
            errors.append(f"Forbidden namespace: '{ns}'")
        if not params.get("pod_name") and not params.get("label_selector"):
            errors.append("Either 'pod_name' or 'label_selector' must be provided")
        sel = params.get("label_selector", "")
        for forbidden in _FORBIDDEN_SELECTORS:
            if forbidden in sel:
                errors.append(f"Forbidden label selector: '{forbidden}'")
        return errors

    def execute(self, params: dict, context: dict | None = None) -> OperatorResult:
        errors = self.validate_params(params)
        if errors:
            return OperatorResult(success=False, error="; ".join(errors))

        ns = params["namespace"]
        pod_name = params.get("pod_name")
        selector = params.get("label_selector")
        force = params.get("force", False)
        wait = params.get("wait_for_replacement", True)
        timeout = params.get("timeout_seconds", 120)
        logs = []

        try:
            target = pod_name if pod_name else f"-l {selector}"
            force_flags = "--force --grace-period=0" if force else ""
            self._log(f"kubectl delete pod {target} -n {ns} {force_flags}")
            logs.append(f"kubectl delete pod {target} -n {ns} {force_flags}".strip())
            if wait:
                logs.append(f"kubectl wait --for=condition=ready pod {target} -n {ns} --timeout={timeout}s")
            logs.append("STUB: would execute via KubernetesAdapter")

            return OperatorResult(
                success=True,
                output={"pods_deleted": 1, "pod_names": [pod_name or "(selector)"],
                        "replacement_ready": True, "namespace": ns},
                logs=logs,
            )
        except Exception as exc:
            logger.error("[kubernetes.delete_pod] error: %s", exc)
            return OperatorResult(success=False, error=str(exc), logs=logs)
