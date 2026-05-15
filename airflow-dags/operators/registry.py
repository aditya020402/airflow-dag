"""
OPERATOR_REGISTRY — single source of truth for all allowed execution units.

Only operators listed here can appear in a resolution YAML plan.
The Airflow alert_executor DAG and the validate.py CI script both import from this module.
No eval, no dynamic imports, no arbitrary shell unless explicitly coded in each operator.
"""
from .restart_service import RestartServiceOperator
from .log_cleanup import LogCleanupOperator
from .cleanup_disk import CleanupDiskOperator
from .restart_vm import RestartVMOperator
from .kubernetes_restart import KubernetesRestartOperator
from .kubernetes_scale import KubernetesScaleOperator
from .http_call import HttpCallOperator
from .database_query import DatabaseQueryOperator
from .airflow_trigger import AirflowTriggerOperator
from .send_notification import SendSlackOperator
from .health_check import HealthCheckOperator
from .flush_cache import FlushRedisOperator
from .restart_container import RestartContainerOperator
from .delete_pod import DeletePodOperator
from .vacuum_table import VacuumTableOperator
from .purge_queue import PurgeQueueOperator
from .silence_alert import SilenceAlertOperator
from .update_configmap import UpdateConfigmapOperator
from .block_ip import BlockIPOperator
from .resize_pvc import ResizePVCOperator
from .toggle_cronjob import ToggleCronjobOperator
from .flush_dns import FlushDNSOperator

OPERATOR_REGISTRY: dict = {
    "ssh.restart_service":           RestartServiceOperator(),
    "log.cleanup":                   LogCleanupOperator(),
    "disk.cleanup_disk":             CleanupDiskOperator(),
    "vm.restart_vm":                 RestartVMOperator(),
    "kubernetes.restart_deployment": KubernetesRestartOperator(),
    "kubernetes.scale_deployment":   KubernetesScaleOperator(),
    "http.call_endpoint":            HttpCallOperator(),
    "database.run_query":            DatabaseQueryOperator(),
    "airflow.trigger_dag":           AirflowTriggerOperator(),
    "notification.send_slack":       SendSlackOperator(),
    "service.health_check":          HealthCheckOperator(),
    "cache.flush_redis":             FlushRedisOperator(),
    "container.restart_container":   RestartContainerOperator(),
    "kubernetes.delete_pod":         DeletePodOperator(),
    "database.vacuum_table":         VacuumTableOperator(),
    "queue.purge_queue":             PurgeQueueOperator(),
    "monitoring.silence_alert":      SilenceAlertOperator(),
    "config.update_configmap":       UpdateConfigmapOperator(),
    "network.block_ip":              BlockIPOperator(),
    "storage.resize_pvc":            ResizePVCOperator(),
    "cron.toggle_cronjob":           ToggleCronjobOperator(),
    "dns.flush_cache":               FlushDNSOperator(),
}

# Frozen whitelist — used by validate.py and the Airflow DAG for strict operator gating.
ALLOWED_OPERATORS: frozenset[str] = frozenset(OPERATOR_REGISTRY.keys())
