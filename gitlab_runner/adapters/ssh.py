"""
SSH-based operator adapters.

Uses the system ssh binary so no extra Python dep is needed in CI.
StrictHostKeyChecking is disabled — runners connect to known internal hosts.
"""
import subprocess
from .base import BaseOperatorAdapter

# Services that may be restarted by automation.
ALLOWED_SERVICES = frozenset({
    "airflow",
    "airflow-scheduler",
    "airflow-webserver",
    "airflow-worker",
    "celery",
    "celerybeat",
    "gunicorn",
    "nginx",
    "postgresql",
    "redis",
    "flower",
})

# Directories that log cleanup is forbidden from touching.
FORBIDDEN_LOG_PATHS = frozenset({"/", "/etc", "/usr", "/bin", "/sbin", "/boot", "/sys", "/proc", "/root"})

_SSH_OPTS = ["-o", "StrictHostKeyChecking=no", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]


def _ssh(host: str, user: str, command: str, timeout: int, key_path: str | None = None) -> str:
    opts = list(_SSH_OPTS)
    if key_path:
        opts += ["-i", key_path]
    cmd = ["ssh"] + opts + [f"{user}@{host}", command]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or f"ssh exited {result.returncode}")
    return result.stdout.strip()


class SSHRestartServiceAdapter(BaseOperatorAdapter):
    def validate_params(self, params: dict) -> None:
        for required in ("host", "service_name"):
            if required not in params:
                raise ValueError(f"Missing required param: {required!r}")
        svc = params["service_name"]
        if svc not in ALLOWED_SERVICES:
            raise ValueError(
                f"Service {svc!r} is not in the allowed list. "
                f"Allowed: {sorted(ALLOWED_SERVICES)}"
            )

    def execute(self, params: dict, timeout: int = 60) -> str:
        host = params["host"]
        service = params["service_name"]
        user = params.get("user", "deploy")
        key_path = params.get("ssh_key_path")

        if self.dry_run:
            return f"[DRY RUN] Would restart '{service}' on {host}"

        out = _ssh(host, user, f"sudo systemctl restart {service}", timeout, key_path)
        # Verify it came up
        status = _ssh(host, user, f"systemctl is-active {service}", timeout, key_path)
        if status != "active":
            raise RuntimeError(f"Service {service!r} is {status!r} after restart")

        return f"Service '{service}' restarted successfully on {host}. Status: {status}\n{out}"


class SSHLogCleanupAdapter(BaseOperatorAdapter):
    def validate_params(self, params: dict) -> None:
        for required in ("host", "log_path", "older_than_days"):
            if required not in params:
                raise ValueError(f"Missing required param: {required!r}")

        log_path = params["log_path"].rstrip("/")
        for forbidden in FORBIDDEN_LOG_PATHS:
            if log_path == forbidden.rstrip("/"):
                raise ValueError(f"Forbidden log_path: {log_path!r}")

        days = params["older_than_days"]
        if not isinstance(days, int) or not (1 <= days <= 90):
            raise ValueError(f"older_than_days must be an integer 1–90, got {days!r}")

    def execute(self, params: dict, timeout: int = 120) -> str:
        host = params["host"]
        log_path = params["log_path"]
        days = params["older_than_days"]
        pattern = params.get("file_pattern", "*.log")
        user = params.get("user", "deploy")
        key_path = params.get("ssh_key_path")

        if self.dry_run:
            count_cmd = f"find {log_path} -name '{pattern}' -mtime +{days} | wc -l"
            count = _ssh(host, user, count_cmd, timeout, key_path) if not self.dry_run else "?"
            return (
                f"[DRY RUN] Would delete files matching '{pattern}' older than {days} days "
                f"in {log_path} on {host}"
            )

        delete_cmd = f"find {log_path} -name '{pattern}' -mtime +{days} -delete -print"
        deleted = _ssh(host, user, delete_cmd, timeout, key_path)
        count = len(deleted.splitlines()) if deleted else 0
        return f"Deleted {count} file(s) from {log_path} on {host}"
