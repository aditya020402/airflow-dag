"""
Kubernetes operator adapter — rolling restarts for deployments.
Imports kubernetes-client lazily so the package is optional for non-k8s runners.
"""
import datetime
import time
from .base import BaseOperatorAdapter

FORBIDDEN_NAMESPACES = frozenset({"kube-system", "kube-public", "kube-node-lease"})


class KubernetesRestartDeploymentAdapter(BaseOperatorAdapter):
    def validate_params(self, params: dict) -> None:
        for required in ("namespace", "deployment_name"):
            if required not in params:
                raise ValueError(f"Missing required param: {required!r}")

        ns = params["namespace"]
        if ns in FORBIDDEN_NAMESPACES:
            raise ValueError(
                f"Namespace {ns!r} is protected. Forbidden: {sorted(FORBIDDEN_NAMESPACES)}"
            )

    def execute(self, params: dict, timeout: int = 300) -> str:
        namespace = params["namespace"]
        deployment = params["deployment_name"]
        wait = params.get("wait_for_rollout", True)

        if self.dry_run:
            return f"[DRY RUN] Would restart deployment '{deployment}' in namespace '{namespace}'"

        try:
            from kubernetes import client as k8s, config as k8s_config
        except ImportError:
            raise RuntimeError(
                "'kubernetes' package is not installed — cannot execute kubernetes operator"
            )

        # Load kubeconfig: in-cluster first, then local
        try:
            k8s_config.load_incluster_config()
        except k8s_config.ConfigException:
            k8s_config.load_kube_config()

        apps_v1 = k8s.AppsV1Api()
        now = datetime.datetime.utcnow().isoformat() + "Z"

        # Rolling restart via annotation patch
        patch = {
            "spec": {
                "template": {
                    "metadata": {
                        "annotations": {"kubectl.kubernetes.io/restartedAt": now}
                    }
                }
            }
        }
        apps_v1.patch_namespaced_deployment(deployment, namespace, patch)

        if not wait:
            return f"Restart patch applied to '{deployment}' in '{namespace}'"

        # Wait for rollout to complete
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            dep = apps_v1.read_namespaced_deployment(deployment, namespace)
            desired = dep.spec.replicas or 0
            ready = dep.status.ready_replicas or 0
            updated = dep.status.updated_replicas or 0
            if ready == desired and updated == desired:
                return f"Deployment '{deployment}' in '{namespace}' fully rolled out ({ready}/{desired} ready)"
            time.sleep(5)

        raise RuntimeError(
            f"Rollout of '{deployment}' in '{namespace}' did not complete within {timeout}s"
        )
