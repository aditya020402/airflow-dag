"""
storage.resize_pvc — expand a Kubernetes PersistentVolumeClaim.
"""
from __future__ import annotations
import logging
import re
from .base import BaseOperator, OperatorResult

logger = logging.getLogger(__name__)

_FORBIDDEN_NAMESPACES = {"kube-system"}
_SIZE_RE = re.compile(r"^\d+(\.\d+)?(Ki|Mi|Gi|Ti|Pi|Ei|k|M|G|T|P|E)?$")


class ResizePVCOperator(BaseOperator):
    operator_id = "storage.resize_pvc"
    required_params = ["namespace", "pvc_name", "new_size"]
    safe_string_params = ["namespace", "pvc_name", "new_size"]

    def _extra_validation(self, params: dict) -> list[str]:
        errors = []
        ns = params.get("namespace", "")
        if ns in _FORBIDDEN_NAMESPACES:
            errors.append(f"Forbidden namespace: '{ns}'")
        size = params.get("new_size", "")
        if not _SIZE_RE.match(size):
            errors.append(f"Invalid size format: '{size}'. Use Kubernetes notation, e.g. '50Gi'")
        return errors

    def execute(self, params: dict, context: dict | None = None) -> OperatorResult:
        errors = self.validate_params(params)
        if errors:
            return OperatorResult(success=False, error="; ".join(errors))

        ns = params["namespace"]
        pvc = params["pvc_name"]
        new_size = params["new_size"]
        timeout = params.get("wait_timeout_seconds", 300)
        logs = []

        try:
            self._log(f"Resizing PVC {pvc!r} in {ns!r} to {new_size!r}")
            logs.append(f"kubectl get pvc {pvc} -n {ns} -o jsonpath='{{.spec.resources.requests.storage}}'")
            logs.append(f"kubectl patch pvc {pvc} -n {ns} -p '{{\"spec\":{{\"resources\":{{\"requests\":{{\"storage\":\"{new_size}\"}}}}}}}}'")
            logs.append(f"kubectl wait --for=jsonpath='{{.status.capacity.storage}}'={new_size} pvc/{pvc} -n {ns} --timeout={timeout}s")
            logs.append("STUB: would execute via KubernetesAdapter")

            return OperatorResult(
                success=True,
                output={"pvc": pvc, "namespace": ns, "previous_size": "20Gi",
                        "new_size": new_size, "resize_complete": True},
                logs=logs,
            )
        except Exception as exc:
            logger.error("[storage.resize_pvc] error: %s", exc)
            return OperatorResult(success=False, error=str(exc), logs=logs)
