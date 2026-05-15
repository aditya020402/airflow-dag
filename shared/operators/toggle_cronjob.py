"""
cron.toggle_cronjob — suspend or resume a Kubernetes CronJob.
"""
from __future__ import annotations
import logging
from .base import BaseOperator, OperatorResult

logger = logging.getLogger(__name__)

_FORBIDDEN_NAMESPACES = {"kube-system", "kube-public"}
_ALLOWED_ACTIONS = {"suspend", "resume"}


class ToggleCronjobOperator(BaseOperator):
    operator_id = "cron.toggle_cronjob"
    required_params = ["namespace", "cronjob_name", "action"]
    safe_string_params = ["namespace", "cronjob_name"]

    def _extra_validation(self, params: dict) -> list[str]:
        errors = []
        ns = params.get("namespace", "")
        if ns in _FORBIDDEN_NAMESPACES:
            errors.append(f"Forbidden namespace: '{ns}'")
        action = params.get("action", "")
        if action not in _ALLOWED_ACTIONS:
            errors.append(f"Invalid action '{action}'. Allowed: {sorted(_ALLOWED_ACTIONS)}")
        return errors

    def execute(self, params: dict, context: dict | None = None) -> OperatorResult:
        errors = self.validate_params(params)
        if errors:
            return OperatorResult(success=False, error="; ".join(errors))

        ns = params["namespace"]
        name = params["cronjob_name"]
        action = params["action"]
        suspend = action == "suspend"
        logs = []

        try:
            self._log(f"CronJob {name!r} in {ns!r}: action={action!r}")
            logs.append(f"kubectl get cronjob {name} -n {ns} -o jsonpath='{{.spec.suspend}}'")
            logs.append(f"kubectl patch cronjob {name} -n {ns} -p '{{\"spec\":{{\"suspend\":{str(suspend).lower()}}}}}'")
            logs.append("STUB: would execute via KubernetesAdapter")

            return OperatorResult(
                success=True,
                output={"cronjob": name, "namespace": ns, "action": action,
                        "previous_suspended": not suspend, "current_suspended": suspend},
                logs=logs,
            )
        except Exception as exc:
            logger.error("[cron.toggle_cronjob] error: %s", exc)
            return OperatorResult(success=False, error=str(exc), logs=logs)
