"""
container.restart_container — restart a Docker or Kubernetes container.
"""
from __future__ import annotations
import logging
from .base import BaseOperator, OperatorResult

logger = logging.getLogger(__name__)

_FORBIDDEN_CONTAINERS = {"airflow-scheduler", "airflow-api-server", "postgres", "etcd"}
_ALLOWED_RUNTIMES = {"docker", "kubernetes"}


class RestartContainerOperator(BaseOperator):
    operator_id = "container.restart_container"
    required_params = ["container_name", "runtime"]
    safe_string_params = ["container_name", "namespace"]

    def _extra_validation(self, params: dict) -> list[str]:
        errors = []
        runtime = params.get("runtime", "")
        if runtime not in _ALLOWED_RUNTIMES:
            errors.append(f"Unsupported runtime '{runtime}'. Allowed: {sorted(_ALLOWED_RUNTIMES)}")
        name = params.get("container_name", "").lower()
        for forbidden in _FORBIDDEN_CONTAINERS:
            if forbidden in name:
                errors.append(f"Container '{name}' matches forbidden pattern '{forbidden}'")
        if runtime == "docker" and not params.get("host"):
            errors.append("'host' is required for docker runtime")
        return errors

    def execute(self, params: dict, context: dict | None = None) -> OperatorResult:
        errors = self.validate_params(params)
        if errors:
            return OperatorResult(success=False, error="; ".join(errors))

        name = params["container_name"]
        runtime = params["runtime"]
        logs = []

        try:
            if runtime == "docker":
                host = params["host"]
                self._log(f"Docker restart {name!r} on {host!r}")
                logs.append(f"ssh {host} docker restart {name}")
                logs.append(f"ssh {host} docker inspect --format='{{{{.State.Status}}}}' {name}")
            else:
                ns = params.get("namespace", "default")
                self._log(f"K8s pod delete {name!r} in {ns!r}")
                logs.append(f"kubectl delete pod {name} -n {ns}")
                logs.append(f"kubectl wait --for=condition=ready pod -l app={name} -n {ns} --timeout=30s")

            logs.append("STUB: would execute via SSHAdapter/KubernetesAdapter")
            return OperatorResult(
                success=True,
                output={"container": name, "runtime": runtime,
                        "previous_status": "running", "current_status": "running",
                        "restart_time_seconds": 5.2},
                logs=logs,
            )
        except Exception as exc:
            logger.error("[container.restart_container] error: %s", exc)
            return OperatorResult(success=False, error=str(exc), logs=logs)
