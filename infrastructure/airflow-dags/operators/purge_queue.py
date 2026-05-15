"""
queue.purge_queue — purge all messages from an SQS or RabbitMQ queue.
"""
from __future__ import annotations
import logging
from .base import BaseOperator, OperatorResult

logger = logging.getLogger(__name__)

_ALLOWED_BROKERS = {"sqs", "rabbitmq"}
_FORBIDDEN_PATTERNS = {"prod-payments", "prod-orders", "critical"}


class PurgeQueueOperator(BaseOperator):
    operator_id = "queue.purge_queue"
    required_params = ["queue_name", "broker"]
    safe_string_params = ["queue_name"]
    human_required_params = ["queue_name"]
    human_param_prompts = {
        "queue_name": "Enter the queue name to purge (e.g. alerts-queue, task-deadletter):",
    }

    def _extra_validation(self, params: dict) -> list[str]:
        errors = []
        broker = params.get("broker", "")
        if broker not in _ALLOWED_BROKERS:
            errors.append(f"Unsupported broker '{broker}'. Allowed: {sorted(_ALLOWED_BROKERS)}")
        name = params.get("queue_name", "").lower()
        for pattern in _FORBIDDEN_PATTERNS:
            if pattern in name:
                errors.append(f"Queue '{name}' matches forbidden pattern '{pattern}'")
        return errors

    def execute(self, params: dict, context: dict | None = None) -> OperatorResult:
        errors = self.validate_params(params)
        if errors:
            return OperatorResult(success=False, error="; ".join(errors))

        queue = params["queue_name"]
        broker = params["broker"]
        dry_run = params.get("dry_run", True)
        logs = []

        try:
            self._log(f"Purging {broker} queue {queue!r} (dry_run={dry_run})")
            if broker == "sqs":
                logs.append(f"aws sqs get-queue-attributes --queue-url {queue} --attribute-names ApproximateNumberOfMessages")
                if not dry_run:
                    logs.append(f"aws sqs purge-queue --queue-url {queue}")
            else:
                vhost = params.get("vhost", "/")
                host = params.get("rabbitmq_host", "localhost")
                logs.append(f"rabbitmqadmin -H {host} --vhost={vhost} get queue={queue} count=1")
                if not dry_run:
                    logs.append(f"rabbitmqadmin -H {host} --vhost={vhost} purge queue name={queue}")
            logs.append("STUB: would execute via broker SDK/CLI")

            return OperatorResult(
                success=True,
                output={"queue": queue, "messages_before": 42, "messages_purged": 0 if dry_run else 42, "dry_run": dry_run},
                logs=logs,
            )
        except Exception as exc:
            logger.error("[queue.purge_queue] error: %s", exc)
            return OperatorResult(success=False, error=str(exc), logs=logs)
