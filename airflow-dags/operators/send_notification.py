"""
notification.send_slack — post a message to a Slack channel.
"""
from __future__ import annotations

import logging
from .base import BaseOperator, OperatorResult

logger = logging.getLogger(__name__)

_FORBIDDEN_CHANNELS = {"#general", "general"}


class SendSlackOperator(BaseOperator):
    operator_id = "notification.send_slack"
    required_params = ["channel", "message"]
    safe_string_params = ["channel"]

    def _extra_validation(self, params: dict) -> list[str]:
        errors = []
        ch = params.get("channel", "").lstrip("#")
        if ch in {c.lstrip("#") for c in _FORBIDDEN_CHANNELS}:
            errors.append(f"Posting to #general is forbidden")
        return errors

    def execute(self, params: dict, context: dict | None = None) -> OperatorResult:
        errors = self.validate_params(params)
        if errors:
            return OperatorResult(success=False, error="; ".join(errors))

        channel = params["channel"]
        message = params["message"]
        username = params.get("username", "AI Alert Triage")
        mention = params.get("mention", "")
        logs = []

        try:
            full_msg = f"{mention} {message}".strip() if mention else message
            self._log(f"Sending to {channel!r}: {full_msg[:60]}")
            logs.append(f"STUB: POST Slack webhook → {channel}: {full_msg[:80]}")

            return OperatorResult(
                success=True,
                output={"ok": True, "channel": channel, "ts": "1234567890.000001"},
                logs=logs,
            )
        except Exception as exc:
            logger.error("[notification.send_slack] error: %s", exc)
            return OperatorResult(success=False, error=str(exc), logs=logs)
