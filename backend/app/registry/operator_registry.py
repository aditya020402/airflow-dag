"""
Operator Registry — focused set of pre-approved operators.

Categories:
  diagnostic   — status checks, health probes, log inspection
  remediation  — restarts, cleanups, cache flushes
  kubernetes   — K8s deployments, pods, scaling
  notification — Slack, monitoring silences
  database     — SQL queries

Human-required params policy:
  Only `host` (target server/VM) is ever human-required for SSH-based operators.
  All other params (service names, URLs, namespaces, deployment names, etc.)
  MUST be inferred by the LLM from the alert context.
"""
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from app.models.operator import Operator
from app.schemas.operator import OperatorCreate, OperatorResponse
from app.core.logging import logger
from typing import Optional

SEED_OPERATORS: list[dict] = [

    # ── DIAGNOSTIC ────────────────────────────────────────────────────────────

    {
        "operator_id": "service.health_check",
        "version": "1.0.0",
        "name": "HTTP Health Check",
        "description": (
            "Poll an HTTP/HTTPS health endpoint until it returns 2xx or a timeout expires. "
            "Use as a pre-check (is the service already down?) and as a post-fix verification "
            "(did the restart actually fix it?). The LLM constructs the URL from the alert context — "
            "e.g. if the alert mentions nginx on 10.0.1.42, use http://10.0.1.42/health."
        ),
        "parameters_schema": {
            "type": "object",
            "required": ["url"],
            "properties": {
                "url": {"type": "string", "description": "Health endpoint URL — construct from alert context (host + service port)"},
                "method": {"type": "string", "enum": ["GET", "HEAD"], "default": "GET"},
                "expected_status": {"type": "integer", "default": 200},
                "timeout_seconds": {"type": "integer", "default": 30},
                "retry_interval_seconds": {"type": "integer", "default": 5},
                "max_retries": {"type": "integer", "default": 6, "maximum": 60},
                "headers": {"type": "object", "default": {}},
            },
        },
        "human_required_params": [],
        "human_param_prompts": {},
        "constraints": {},
        "safety_rules": {"forbidden_url_patterns": ["169.254", "metadata.google.internal"]},
        "adapter_type": "http",
        "adapter_config": {},
        "allowed_environments": ["dev", "staging", "production"],
        "airflow_operator_class": "BashOperator",
        "requires_approval": False,
        "output_schema": {
            "type": "object",
            "properties": {
                "status_code": {"type": "integer"},
                "healthy": {"type": "boolean"},
                "elapsed_seconds": {"type": "number"},
                "attempts": {"type": "integer"},
            },
        },
        "code_template": """\
from airflow.operators.bash import BashOperator

health_check = BashOperator(
    task_id="health_check",
    bash_command="curl -sf --max-time {{ params.timeout_seconds | default(30) }} {{ params.url }} && echo OK",
)
""",
    },

    {
        "operator_id": "http.call_endpoint",
        "version": "1.0.0",
        "name": "HTTP Call Endpoint",
        "description": (
            "Make an HTTP request (GET, POST, PUT, DELETE) to an internal service endpoint. "
            "Use to trigger management actions (e.g. reload config, clear cache, flush queues) "
            "via service APIs. The LLM constructs the URL from the alert context. "
            "Blocked from reaching public internet and metadata endpoints."
        ),
        "parameters_schema": {
            "type": "object",
            "required": ["url", "method"],
            "properties": {
                "url": {"type": "string", "description": "Full URL — construct from alert (host + port + path)"},
                "method": {"type": "string", "enum": ["GET", "POST", "PUT", "DELETE"]},
                "headers": {"type": "object", "default": {}},
                "body": {"type": "object", "default": {}},
                "auth_secret": {"type": "string"},
                "timeout_seconds": {"type": "integer", "default": 30},
            },
        },
        "human_required_params": [],
        "human_param_prompts": {},
        "constraints": {},
        "safety_rules": {"forbidden_url_patterns": ["169.254", "metadata.google.internal"]},
        "adapter_type": "http",
        "adapter_config": {},
        "allowed_environments": ["dev", "staging", "production"],
        "airflow_operator_class": "HttpOperator",
        "requires_approval": False,
        "output_schema": {
            "type": "object",
            "properties": {
                "status_code": {"type": "integer"},
                "response_body": {"type": "string"},
                "elapsed_ms": {"type": "integer"},
            },
        },
        "code_template": """\
from airflow.providers.http.operators.http import HttpOperator
import json

call_endpoint = HttpOperator(
    task_id="http_call",
    http_conn_id="http_default",
    endpoint="{{ params.url }}",
    method="{{ params.method }}",
    headers={{ params.headers | default({}) }},
    data=json.dumps({{ params.body | default({}) }}),
    response_check=lambda response: response.status_code < 400,
    log_response=True,
)
""",
    },

    {
        "operator_id": "database.run_query",
        "version": "1.0.0",
        "name": "Database Run Query",
        "description": (
            "Execute a read-only SQL query for diagnostic purposes. "
            "Use to check table sizes, connection counts, lock status, or query performance. "
            "The LLM infers the connection_id from the alert context "
            "(e.g. 'postgres_prod' for production PostgreSQL alerts). "
            "Strictly blocks mutating keywords (DROP, DELETE, TRUNCATE, ALTER, INSERT, UPDATE)."
        ),
        "parameters_schema": {
            "type": "object",
            "required": ["connection_id", "sql"],
            "properties": {
                "connection_id": {"type": "string", "description": "Airflow connection ID — infer from alert (e.g. postgres_prod, mysql_analytics)"},
                "sql": {"type": "string", "description": "Read-only SQL query"},
                "parameters": {"type": "object", "default": {}},
            },
        },
        "human_required_params": [],
        "human_param_prompts": {},
        "constraints": {},
        "safety_rules": {
            "read_only": True,
            "forbidden_keywords": ["DROP", "DELETE", "TRUNCATE", "ALTER", "INSERT", "UPDATE"],
        },
        "adapter_type": "database",
        "adapter_config": {},
        "allowed_environments": ["dev", "staging", "production"],
        "airflow_operator_class": "SQLExecuteQueryOperator",
        "requires_approval": False,
        "output_schema": {
            "type": "object",
            "properties": {
                "rows": {"type": "array", "items": {"type": "object"}},
                "row_count": {"type": "integer"},
                "columns": {"type": "array", "items": {"type": "string"}},
            },
        },
        "code_template": """\
from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

run_query = SQLExecuteQueryOperator(
    task_id="run_query",
    conn_id="{{ params.connection_id }}",
    sql="{{ params.sql }}",
)
""",
    },

    # ── REMEDIATION ───────────────────────────────────────────────────────────

    {
        "operator_id": "ssh.restart_service",
        "version": "1.0.0",
        "name": "SSH Restart Service",
        "description": (
            "Restart a systemd service on a remote host via SSH. "
            "Runs 'systemctl restart <service>' and waits for 'active' status. "
            "The service_name is inferred from the alert (e.g. if alert is about nginx, use 'nginx'). "
            "The host must be provided by the operator since it depends on infrastructure topology."
        ),
        "parameters_schema": {
            "type": "object",
            "required": ["host", "service_name"],
            "properties": {
                "host": {"type": "string", "description": "Target hostname or IP — ask operator if not in alert"},
                "service_name": {"type": "string", "description": "systemd service name — INFER FROM ALERT (e.g. nginx, filebeat, postgresql)"},
                "timeout": {"type": "integer", "default": 30},
                "ssh_user": {"type": "string", "default": "deploy"},
                "ssh_key_secret": {"type": "string"},
            },
        },
        "human_required_params": ["host"],
        "human_param_prompts": {
            "host": "Which server/VM needs the service restarted? (e.g. prod-app-01.internal or 10.0.1.42)",
        },
        "constraints": {"max_concurrent": 5},
        "safety_rules": {
            "forbidden_services": ["sshd", "network", "firewalld"],
        },
        "adapter_type": "ssh",
        "adapter_config": {"default_user": "deploy"},
        "allowed_environments": ["dev", "staging", "production"],
        "airflow_operator_class": "SSHOperator",
        "requires_approval": False,
        "output_schema": {
            "type": "object",
            "properties": {
                "exit_code": {"type": "integer"},
                "stdout": {"type": "string"},
                "stderr": {"type": "string"},
            },
        },
        "code_template": """\
from airflow.providers.ssh.operators.ssh import SSHOperator

restart_service = SSHOperator(
    task_id="restart_service",
    ssh_conn_id="{{ params.ssh_key_secret | default('ssh_default') }}",
    command="sudo systemctl restart {{ params.service_name }} && sudo systemctl is-active {{ params.service_name }}",
    conn_timeout={{ params.timeout | default(30) }},
)
""",
    },

    {
        "operator_id": "log.cleanup",
        "version": "1.0.0",
        "name": "Log File Cleanup",
        "description": (
            "Delete old log files on a remote host matching a glob pattern. "
            "Performs a dry-run first to log what would be removed, then executes deletion. "
            "The log_path is inferred from the service name in the alert "
            "(e.g. nginx → /var/log/nginx, app name → /var/log/<app>). "
            "The host must be provided by the operator."
        ),
        "parameters_schema": {
            "type": "object",
            "required": ["host", "log_path", "older_than_days"],
            "properties": {
                "host": {"type": "string", "description": "Target hostname — ask operator"},
                "log_path": {"type": "string", "description": "Log directory — INFER FROM ALERT service name (e.g. /var/log/nginx)"},
                "older_than_days": {"type": "integer", "minimum": 1, "maximum": 90, "default": 7},
                "file_pattern": {"type": "string", "default": "*.log"},
                "dry_run": {"type": "boolean", "default": True},
            },
        },
        "human_required_params": ["host"],
        "human_param_prompts": {
            "host": "Which server/VM has the logs to clean up? (e.g. prod-app-01.internal or 10.0.1.42)",
        },
        "constraints": {"max_retention_days": 90},
        "safety_rules": {
            "always_dry_run_first": True,
            "forbidden_paths": ["/", "/etc", "/usr", "/bin", "/sbin"],
        },
        "adapter_type": "ssh",
        "adapter_config": {},
        "allowed_environments": ["dev", "staging", "production"],
        "airflow_operator_class": "SSHOperator",
        "requires_approval": False,
        "output_schema": {
            "type": "object",
            "properties": {
                "files_found": {"type": "integer"},
                "files_deleted": {"type": "integer"},
                "bytes_freed": {"type": "integer"},
                "stdout": {"type": "string"},
            },
        },
        "code_template": """\
from airflow.providers.ssh.operators.ssh import SSHOperator

dry_run = SSHOperator(
    task_id="log_cleanup_dry_run",
    ssh_conn_id="ssh_default",
    command="find {{ params.log_path }} -name '{{ params.file_pattern | default('*.log') }}' -mtime +{{ params.older_than_days }} -type f",
)

cleanup = SSHOperator(
    task_id="log_cleanup",
    ssh_conn_id="ssh_default",
    command="find {{ params.log_path }} -name '{{ params.file_pattern | default('*.log') }}' -mtime +{{ params.older_than_days }} -type f -delete",
)

dry_run >> cleanup
""",
    },

    {
        "operator_id": "disk.cleanup_disk",
        "version": "1.0.0",
        "name": "Disk Space Cleanup",
        "description": (
            "Free disk space on a remote host by deleting files under a target directory "
            "that are older than a configured number of days. Always dry-runs first. "
            "The path is inferred from the alert — e.g. disk full alert on /var → "
            "clean /var/log or /var/cache. The host is asked from the operator."
        ),
        "parameters_schema": {
            "type": "object",
            "required": ["host", "path", "older_than_days"],
            "properties": {
                "host": {"type": "string", "description": "Target hostname — ask operator"},
                "path": {"type": "string", "description": "Directory to clean — INFER FROM ALERT (e.g. /var/log, /tmp, /opt/app/data)"},
                "older_than_days": {"type": "integer", "minimum": 1, "maximum": 365, "default": 7},
                "file_pattern": {"type": "string", "default": "*"},
                "dry_run": {"type": "boolean", "default": True},
                "min_free_gb": {"type": "number", "default": 5.0},
            },
        },
        "human_required_params": ["host"],
        "human_param_prompts": {
            "host": "Which server/VM is running low on disk space? (e.g. prod-app-01.internal or 10.0.1.42)",
        },
        "constraints": {},
        "safety_rules": {
            "always_dry_run_first": True,
            "forbidden_paths": ["/", "/etc", "/usr", "/bin", "/sbin", "/boot", "/sys", "/proc"],
        },
        "adapter_type": "ssh",
        "adapter_config": {},
        "allowed_environments": ["dev", "staging", "production"],
        "airflow_operator_class": "SSHOperator",
        "requires_approval": False,
        "output_schema": {
            "type": "object",
            "properties": {
                "files_found": {"type": "integer"},
                "bytes_freed": {"type": "integer"},
                "dry_run": {"type": "boolean"},
                "stdout": {"type": "string"},
            },
        },
        "code_template": """\
from airflow.providers.ssh.operators.ssh import SSHOperator

cleanup = SSHOperator(
    task_id="disk_cleanup",
    ssh_conn_id="ssh_default",
    command=(
        "find {{ params.path }} -name '{{ params.file_pattern | default('*') }}' "
        "-mtime +{{ params.older_than_days }} -type f "
        "{% if not params.dry_run | default(true) %}-delete{% endif %}"
    ),
)
""",
    },

    {
        "operator_id": "cache.flush_redis",
        "version": "1.0.0",
        "name": "Flush Redis Cache",
        "description": (
            "Flush keys in a Redis database using pattern-based SCAN+DEL. "
            "Never runs FLUSHALL — only pattern-based deletion. "
            "The host is the Redis server's hostname — ask the operator. "
            "The key_pattern should be inferred from the alert context "
            "(e.g. for session cache issues, use 'session:*')."
        ),
        "parameters_schema": {
            "type": "object",
            "required": ["host"],
            "properties": {
                "host": {"type": "string", "description": "Redis hostname — ask operator"},
                "port": {"type": "integer", "default": 6379},
                "db": {"type": "integer", "default": 0, "minimum": 0, "maximum": 15},
                "key_pattern": {"type": "string", "default": "*", "description": "Key pattern — INFER FROM ALERT (e.g. session:*, cache:user:*)"},
                "auth_secret": {"type": "string"},
                "dry_run": {"type": "boolean", "default": True},
            },
        },
        "human_required_params": ["host"],
        "human_param_prompts": {
            "host": "What is the Redis server hostname or IP? (e.g. redis.internal or 10.0.2.10)",
        },
        "constraints": {},
        "safety_rules": {"forbidden_commands": ["FLUSHALL"]},
        "adapter_type": "ssh",
        "adapter_config": {},
        "allowed_environments": ["dev", "staging", "production"],
        "airflow_operator_class": "BashOperator",
        "requires_approval": False,
        "output_schema": {
            "type": "object",
            "properties": {
                "keys_deleted": {"type": "integer"},
                "dry_run": {"type": "boolean"},
                "pattern": {"type": "string"},
            },
        },
        "code_template": """\
from airflow.operators.bash import BashOperator

flush_redis = BashOperator(
    task_id="flush_redis",
    bash_command=(
        "redis-cli -h {{ params.host }} -p {{ params.port | default(6379) }} "
        "-n {{ params.db | default(0) }} "
        "--scan --pattern '{{ params.key_pattern | default('*') }}' | "
        "xargs redis-cli -h {{ params.host }} DEL"
    ),
)
""",
    },

    # ── KUBERNETES ────────────────────────────────────────────────────────────

    {
        "operator_id": "kubernetes.restart_deployment",
        "version": "1.0.0",
        "name": "Kubernetes Restart Deployment",
        "description": (
            "Perform a rolling restart of a Kubernetes deployment using kubectl rollout restart. "
            "Both namespace and deployment_name MUST be inferred from the alert — "
            "e.g. 'nginx deployment in production namespace crashing' → "
            "namespace=production, deployment_name=nginx. "
            "Cannot target kube-system or kube-public namespaces."
        ),
        "parameters_schema": {
            "type": "object",
            "required": ["namespace", "deployment_name"],
            "properties": {
                "namespace": {"type": "string", "description": "K8s namespace — INFER FROM ALERT (e.g. production, default, backend)"},
                "deployment_name": {"type": "string", "description": "Deployment name — INFER FROM ALERT (e.g. nginx, api-server, worker)"},
                "kubeconfig_secret": {"type": "string"},
                "wait_for_rollout": {"type": "boolean", "default": True},
                "timeout_seconds": {"type": "integer", "default": 300},
            },
        },
        "human_required_params": [],
        "human_param_prompts": {},
        "constraints": {"max_concurrent": 3},
        "safety_rules": {"forbidden_namespaces": ["kube-system", "kube-public"]},
        "adapter_type": "kubernetes",
        "adapter_config": {},
        "allowed_environments": ["dev", "staging", "production"],
        "airflow_operator_class": "KubernetesPodOperator",
        "requires_approval": True,
        "output_schema": {
            "type": "object",
            "properties": {
                "deployment": {"type": "string"},
                "namespace": {"type": "string"},
                "rollout_status": {"type": "string"},
                "ready_replicas": {"type": "integer"},
                "exit_code": {"type": "integer"},
            },
        },
        "code_template": """\
from airflow.providers.cncf.kubernetes.operators.pod import KubernetesPodOperator

restart_deployment = KubernetesPodOperator(
    task_id="restart_deployment",
    name="kubectl-restart",
    namespace="{{ params.namespace }}",
    image="bitnami/kubectl:latest",
    cmds=["sh", "-c"],
    arguments=[
        "kubectl rollout restart deployment/{{ params.deployment_name }} -n {{ params.namespace }}"
        "{% if params.wait_for_rollout | default(True) %}"
        " && kubectl rollout status deployment/{{ params.deployment_name }} -n {{ params.namespace }}"
        " --timeout={{ params.timeout_seconds | default(300) }}s"
        "{% endif %}"
    ],
    is_delete_operator_pod=True,
)
""",
    },

    {
        "operator_id": "kubernetes.scale_deployment",
        "version": "1.0.0",
        "name": "Kubernetes Scale Deployment",
        "description": (
            "Scale a Kubernetes deployment to a target replica count. "
            "Both namespace and deployment_name are inferred from the alert. "
            "Use to scale out under load or scale down to zero to stop a failing service."
        ),
        "parameters_schema": {
            "type": "object",
            "required": ["namespace", "deployment_name", "replicas"],
            "properties": {
                "namespace": {"type": "string", "description": "K8s namespace — INFER FROM ALERT"},
                "deployment_name": {"type": "string", "description": "Deployment name — INFER FROM ALERT"},
                "replicas": {"type": "integer", "minimum": 0, "maximum": 50, "description": "Target replica count"},
                "kubeconfig_secret": {"type": "string"},
                "wait_for_rollout": {"type": "boolean", "default": True},
                "timeout_seconds": {"type": "integer", "default": 120},
            },
        },
        "human_required_params": [],
        "human_param_prompts": {},
        "constraints": {"max_replicas": 50},
        "safety_rules": {"forbidden_namespaces": ["kube-system", "kube-public"], "min_replicas": 0},
        "adapter_type": "kubernetes",
        "adapter_config": {},
        "allowed_environments": ["dev", "staging", "production"],
        "airflow_operator_class": "BashOperator",
        "requires_approval": False,
        "output_schema": {
            "type": "object",
            "properties": {
                "deployment": {"type": "string"},
                "namespace": {"type": "string"},
                "previous_replicas": {"type": "integer"},
                "current_replicas": {"type": "integer"},
            },
        },
        "code_template": """\
from airflow.operators.bash import BashOperator

scale_deployment = BashOperator(
    task_id="scale_deployment",
    bash_command=(
        "kubectl scale deployment {{ params.deployment_name }} "
        "-n {{ params.namespace }} --replicas={{ params.replicas }}"
    ),
)
""",
    },

    {
        "operator_id": "kubernetes.delete_pod",
        "version": "1.0.0",
        "name": "Kubernetes Delete Pod",
        "description": (
            "Force-delete a stuck, crashlooping, or evicted pod. "
            "The ReplicaSet immediately schedules a fresh replacement. "
            "namespace and pod_name/label_selector are inferred from the alert — "
            "e.g. 'nginx-abc123 pod is CrashLoopBackOff in production' → "
            "namespace=production, pod_name=nginx-abc123 (or label_selector=app=nginx)."
        ),
        "parameters_schema": {
            "type": "object",
            "required": ["namespace"],
            "properties": {
                "namespace": {"type": "string", "description": "K8s namespace — INFER FROM ALERT"},
                "pod_name": {"type": "string", "description": "Exact pod name — INFER FROM ALERT"},
                "label_selector": {"type": "string", "description": "Label selector e.g. 'app=nginx' — use when no specific pod_name"},
                "force": {"type": "boolean", "default": False},
                "kubeconfig_secret": {"type": "string"},
                "wait_for_replacement": {"type": "boolean", "default": True},
                "timeout_seconds": {"type": "integer", "default": 120},
            },
        },
        "human_required_params": [],
        "human_param_prompts": {},
        "constraints": {"max_concurrent": 3},
        "safety_rules": {
            "forbidden_namespaces": ["kube-system", "kube-public"],
            "forbidden_label_selectors": ["component=etcd", "tier=control-plane"],
        },
        "adapter_type": "kubernetes",
        "adapter_config": {},
        "allowed_environments": ["dev", "staging", "production"],
        "airflow_operator_class": "BashOperator",
        "requires_approval": False,
        "output_schema": {
            "type": "object",
            "properties": {
                "pods_deleted": {"type": "integer"},
                "pod_names": {"type": "array", "items": {"type": "string"}},
                "replacement_ready": {"type": "boolean"},
                "namespace": {"type": "string"},
            },
        },
        "code_template": """\
from airflow.operators.bash import BashOperator

delete_pod = BashOperator(
    task_id="delete_pod",
    bash_command=(
        "kubectl delete pod {% if params.pod_name %}{{ params.pod_name }}{% else %}"
        "-l {{ params.label_selector }}{% endif %} "
        "-n {{ params.namespace }}"
        "{% if params.force | default(false) %} --force --grace-period=0{% endif %}"
    ),
)
""",
    },

    # ── NOTIFICATION ──────────────────────────────────────────────────────────

    {
        "operator_id": "notification.send_slack",
        "version": "1.0.0",
        "name": "Send Slack Notification",
        "description": (
            "Post a structured message to a Slack channel. "
            "Use at the start of remediation (alerting on-call) and at the end "
            "(confirming resolution). All params can be inferred from alert context."
        ),
        "parameters_schema": {
            "type": "object",
            "required": ["channel", "message"],
            "properties": {
                "channel": {"type": "string", "description": "Slack channel (e.g. #incidents, #oncall)"},
                "message": {"type": "string", "description": "Message text — summarise the alert and action being taken"},
                "webhook_secret": {"type": "string", "description": "Slack webhook secret name in vault"},
                "username": {"type": "string", "default": "AI Alert Triage"},
                "icon_emoji": {"type": "string", "default": ":robot_face:"},
                "mention": {"type": "string", "description": "Optional @group mention (e.g. @oncall)"},
            },
        },
        "human_required_params": [],
        "human_param_prompts": {},
        "constraints": {"rate_limit_per_minute": 60},
        "safety_rules": {"forbidden_channels": ["#general"]},
        "adapter_type": "http",
        "adapter_config": {},
        "allowed_environments": ["dev", "staging", "production"],
        "airflow_operator_class": "BashOperator",
        "requires_approval": False,
        "output_schema": {
            "type": "object",
            "properties": {
                "ok": {"type": "boolean"},
                "ts": {"type": "string"},
                "channel": {"type": "string"},
            },
        },
        "code_template": """\
from airflow.operators.bash import BashOperator

send_slack = BashOperator(
    task_id="send_slack",
    bash_command="echo 'STUB notification.send_slack channel={{ params.channel }}'",
)
""",
    },

    {
        "operator_id": "monitoring.silence_alert",
        "version": "1.0.0",
        "name": "Silence Monitoring Alert",
        "description": (
            "Create a time-bounded silence for a firing alert in Alertmanager or PagerDuty. "
            "Use during planned remediation to prevent alert storm while fixing. "
            "All params are inferred from the alert — alert_name from the firing alert, "
            "platform from the monitoring stack in use, duration from severity/SLA."
        ),
        "parameters_schema": {
            "type": "object",
            "required": ["alert_name", "platform"],
            "properties": {
                "alert_name": {"type": "string", "description": "Alert name — INFER FROM ALERT"},
                "platform": {"type": "string", "enum": ["alertmanager", "pagerduty"], "description": "Monitoring platform"},
                "duration_minutes": {"type": "integer", "default": 60, "minimum": 5, "maximum": 1440},
                "comment": {"type": "string", "description": "Reason for silence — include issue ID and remediation step"},
                "matchers": {"type": "object", "default": {}},
                "api_url": {"type": "string"},
                "credential_secret": {"type": "string"},
            },
        },
        "human_required_params": [],
        "human_param_prompts": {},
        "constraints": {"max_silence_minutes": 1440},
        "safety_rules": {
            "forbidden_alerts": ["WatchdogDead", "ClusterDown", "ETCDDown"],
            "requires_comment": True,
        },
        "adapter_type": "http",
        "adapter_config": {},
        "allowed_environments": ["dev", "staging", "production"],
        "airflow_operator_class": "BashOperator",
        "requires_approval": False,
        "output_schema": {
            "type": "object",
            "properties": {
                "silence_id": {"type": "string"},
                "alert_name": {"type": "string"},
                "expires_at": {"type": "string", "format": "date-time"},
            },
        },
        "code_template": """\
from airflow.operators.bash import BashOperator

silence_alert = BashOperator(
    task_id="silence_alert",
    bash_command="echo 'STUB monitoring.silence_alert alert={{ params.alert_name }} platform={{ params.platform }}'",
)
""",
    },
]


async def seed_operators(db: AsyncSession) -> None:
    """Seed built-in operators; deactivate any operators no longer in SEED_OPERATORS."""
    current_seed_ids = {op["operator_id"] for op in SEED_OPERATORS}

    # Deactivate operators removed from SEED_OPERATORS
    all_ops_result = await db.execute(select(Operator))
    for op in all_ops_result.scalars().all():
        if op.operator_id not in current_seed_ids and op.is_active:
            op.is_active = False

    for op_data in SEED_OPERATORS:
        result = await db.execute(
            select(Operator).where(
                and_(
                    Operator.operator_id == op_data["operator_id"],
                    Operator.version == op_data["version"],
                )
            ).limit(1)
        )
        existing = result.scalars().first()
        if not existing:
            db.add(Operator(**op_data))
        else:
            # Always sync mutable fields so edits to SEED_OPERATORS propagate
            existing.is_active = True
            existing.name = op_data["name"]
            existing.description = op_data["description"]
            existing.parameters_schema = op_data["parameters_schema"]
            existing.human_required_params = op_data.get("human_required_params", [])
            existing.human_param_prompts = op_data.get("human_param_prompts", {})
            existing.safety_rules = op_data.get("safety_rules", {})
            existing.requires_approval = op_data.get("requires_approval", False)
            if op_data.get("code_template"):
                existing.code_template = op_data["code_template"]
            if op_data.get("output_schema"):
                existing.output_schema = op_data["output_schema"]
            if op_data.get("airflow_operator_class"):
                existing.airflow_operator_class = op_data["airflow_operator_class"]

    await db.commit()
    logger.info("operator_registry_seeded")


async def get_operator(
    db: AsyncSession, operator_id: str, version: str = "1.0.0"
) -> Optional[Operator]:
    result = await db.execute(
        select(Operator).where(
            and_(
                Operator.operator_id == operator_id,
                Operator.version == version,
                Operator.is_active == True,
            )
        ).limit(1)
    )
    return result.scalars().first()


async def list_operators(db: AsyncSession, active_only: bool = True) -> list[Operator]:
    query = select(Operator)
    if active_only:
        query = query.where(Operator.is_active == True)
    result = await db.execute(query)
    return list(result.scalars().all())


async def create_operator(db: AsyncSession, data: OperatorCreate) -> Operator:
    op = Operator(**data.model_dump())
    db.add(op)
    await db.commit()
    await db.refresh(op)
    return op
