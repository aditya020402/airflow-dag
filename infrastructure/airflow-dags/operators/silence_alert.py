"""
monitoring.silence_alert — create a time-bounded silence in Alertmanager or PagerDuty.
"""
from __future__ import annotations
import logging
from datetime import datetime, timezone, timedelta
from .base import BaseOperator, OperatorResult

logger = logging.getLogger(__name__)

_ALLOWED_PLATFORMS = {"alertmanager", "pagerduty"}
_FORBIDDEN_ALERTS = {"WatchdogDead", "ClusterDown", "ETCDDown", "KubeAPIServerDown"}


class SilenceAlertOperator(BaseOperator):
    operator_id = "monitoring.silence_alert"
    required_params = ["alert_name", "platform"]
    safe_string_params = ["alert_name"]

    def _extra_validation(self, params: dict) -> list[str]:
        errors = []
        platform = params.get("platform", "")
        if platform not in _ALLOWED_PLATFORMS:
            errors.append(f"Unsupported platform '{platform}'. Allowed: {sorted(_ALLOWED_PLATFORMS)}")
        alert = params.get("alert_name", "")
        if alert in _FORBIDDEN_ALERTS:
            errors.append(f"Alert '{alert}' is critical and cannot be silenced via automation")
        if not params.get("comment"):
            errors.append("'comment' is required for audit trail when silencing alerts")
        duration = params.get("duration_minutes", 120)
        if not isinstance(duration, int) or duration < 5 or duration > 1440:
            errors.append("duration_minutes must be an integer 5–1440")
        return errors

    def execute(self, params: dict, context: dict | None = None) -> OperatorResult:
        errors = self.validate_params(params)
        if errors:
            return OperatorResult(success=False, error="; ".join(errors))

        alert = params["alert_name"]
        platform = params["platform"]
        duration = params.get("duration_minutes", 120)
        comment = params.get("comment", "")
        logs = []

        try:
            expires = datetime.now(timezone.utc) + timedelta(minutes=duration)
            expires_str = expires.isoformat()
            silence_id = f"silence-{alert.lower()}-{duration}m"

            self._log(f"Silencing {alert!r} on {platform!r} for {duration}m (comment: {comment[:50]})")
            if platform == "alertmanager":
                logs.append(f"POST {params.get('api_url', 'http://alertmanager:9093')}/api/v2/silences")
                logs.append(f"payload: matchers=[{{name='alertname',value='{alert}'}}] endsAt={expires_str}")
            else:
                logs.append(f"POST https://api.pagerduty.com/incidents/{alert}/snooze")
                logs.append(f"duration={duration * 60}s comment={comment!r}")
            logs.append("STUB: would call monitoring platform API")

            return OperatorResult(
                success=True,
                output={"silence_id": silence_id, "alert_name": alert,
                        "expires_at": expires_str, "platform": platform},
                logs=logs,
            )
        except Exception as exc:
            logger.error("[monitoring.silence_alert] error: %s", exc)
            return OperatorResult(success=False, error=str(exc), logs=logs)
