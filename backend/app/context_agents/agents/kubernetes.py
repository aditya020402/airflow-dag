"""
Kubernetes Context Agent

Specialises in K8s-native issues: pod crashes, OOMKilled containers,
node pressure, scheduling failures, PVC issues, and resource quota limits.

Also handles service mesh, ingress, and Helm release problems.
"""
from langchain_core.tools import BaseTool
from app.context_agents.base import BaseContextAgent
from app.context_agents.registry import registry
from app.context_agents.tools import (
    FetchLogsTool,
    FetchMetricsTool,
    FetchTopologyTool,
    FetchAlertHistoryTool,
    FetchRunbooksTool,
    SearchKnowledgeBaseTool,
)


@registry.register
class KubernetesAgent(BaseContextAgent):
    @property
    def name(self) -> str:
        return "kubernetes"

    @property
    def domain(self) -> str:
        return "kubernetes"

    @property
    def description(self) -> str:
        return (
            "Investigates Kubernetes issues: pod crashes, OOMKilled containers, "
            "node pressure, scheduling failures, PVC problems, and resource limits."
        )

    @property
    def keywords(self) -> list[str]:
        return [
            "kubernetes", "k8s", "pod", "container", "node", "oomkilled",
            "crashloopbackoff", "evicted", "pending", "imagepullbackoff",
            "deployment", "statefulset", "daemonset", "replicaset",
            "pvc", "persistent volume", "namespace", "resource quota",
            "helm", "ingress", "service mesh", "istio", "cilium",
            "scheduling", "taint", "toleration", "affinity",
        ]

    @property
    def tools(self) -> list[BaseTool]:
        return [
            FetchLogsTool(),
            FetchMetricsTool(),
            FetchTopologyTool(),
            FetchAlertHistoryTool(),
            FetchRunbooksTool(),
            SearchKnowledgeBaseTool(),
        ]

    @property
    def system_prompt(self) -> str:
        return (
            "You are a Kubernetes platform engineer and SRE. "
            "Investigate the alert by:\n"
            "1. Fetching pod/container logs — look for crash reasons, OOMKilled signals, "
            "startup probe failures\n"
            "2. Getting cluster metrics: node CPU/memory pressure, pod restart counts, "
            "pending pods, resource utilisation vs limits\n"
            "3. Checking service topology for dependent K8s services\n"
            "4. Searching past K8s incidents for similar failure patterns\n"
            "5. Finding K8s-specific runbooks (CrashLoopBackOff remediation, OOMKill fixes, etc.)\n\n"
            "Focus on: resource limit sizing, liveness/readiness probe configuration, "
            "node affinity issues, PVC binding, image pull failures, "
            "and horizontal pod autoscaler behaviour.\n\n"
            "Return JSON: {relevant: bool, confidence: float 0-1, summary: str, "
            "findings: [{source, category, severity, summary, detail}], "
            "recommended_actions: [str]}"
        )
