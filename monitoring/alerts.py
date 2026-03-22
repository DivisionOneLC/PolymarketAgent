"""
Alert system for critical agent events.

Monitors for large drawdowns, failed orders, API errors,
and other conditions that require attention.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

logger = logging.getLogger(__name__)


@dataclass
class Alert:
    """A single alert raised by the monitoring system."""

    level: str  # "warning" or "critical"
    message: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))
    acknowledged: bool = False

    def __str__(self) -> str:
        tag = self.level.upper()
        ts = self.timestamp.strftime("%H:%M:%S")
        ack = " [ACK]" if self.acknowledged else ""
        return f"[{tag}] {ts} — {self.message}{ack}"


class AlertManager:
    """
    Evaluates agent state against configurable thresholds and
    produces alerts when conditions are breached.

    Tracks active (unacknowledged) alerts and provides methods
    for each category of check: drawdown, error rate, API health.
    """

    def __init__(
        self,
        max_drawdown_alert_pct: float = 0.15,
        max_consecutive_errors: int = 5,
        api_timeout_seconds: float = 300.0,
    ) -> None:
        self.max_drawdown_alert_pct = max_drawdown_alert_pct
        self.max_consecutive_errors = max_consecutive_errors
        self.api_timeout_seconds = api_timeout_seconds
        self._alerts: list[Alert] = []

    # ------------------------------------------------------------------
    # Check methods — each returns an Alert when the condition is met
    # ------------------------------------------------------------------

    def check_drawdown(self, current_pnl: float, peak_pnl: float) -> Alert | None:
        """
        Check if the current drawdown from peak exceeds the threshold.

        Args:
            current_pnl: Current cumulative P&L.
            peak_pnl: Highest cumulative P&L observed so far.

        Returns:
            An Alert if the drawdown exceeds the configured threshold,
            otherwise None.
        """
        if peak_pnl <= 0:
            return None

        drawdown = (peak_pnl - current_pnl) / abs(peak_pnl)

        if drawdown >= self.max_drawdown_alert_pct:
            level = "critical" if drawdown >= self.max_drawdown_alert_pct * 2 else "warning"
            alert = Alert(
                level=level,
                message=(
                    f"Drawdown {drawdown:.1%} from peak "
                    f"(peak=${peak_pnl:,.2f}, current=${current_pnl:,.2f})"
                ),
            )
            self._alerts.append(alert)
            logger.warning("Alert raised: %s", alert)
            return alert

        return None

    def check_error_rate(self, recent_errors: int) -> Alert | None:
        """
        Check if consecutive errors exceed the allowed maximum.

        Args:
            recent_errors: Number of consecutive errors observed.

        Returns:
            An Alert if the threshold is exceeded, otherwise None.
        """
        if recent_errors >= self.max_consecutive_errors:
            level = "critical" if recent_errors >= self.max_consecutive_errors * 2 else "warning"
            alert = Alert(
                level=level,
                message=f"High error rate: {recent_errors} consecutive errors",
            )
            self._alerts.append(alert)
            logger.warning("Alert raised: %s", alert)
            return alert

        return None

    def check_api_health(self, last_successful_call_time: float) -> Alert | None:
        """
        Check if the time since the last successful API call is too long.

        Args:
            last_successful_call_time: Unix timestamp of the last successful
                API call (as returned by ``time.time()``).

        Returns:
            An Alert if the API has been unresponsive beyond the configured
            timeout, otherwise None.
        """
        elapsed = time.time() - last_successful_call_time

        if elapsed > self.api_timeout_seconds:
            elapsed_min = elapsed / 60
            level = "critical" if elapsed > self.api_timeout_seconds * 2 else "warning"
            alert = Alert(
                level=level,
                message=f"API unresponsive for {elapsed_min:.1f} minutes",
            )
            self._alerts.append(alert)
            logger.warning("Alert raised: %s", alert)
            return alert

        return None

    # ------------------------------------------------------------------
    # Alert management
    # ------------------------------------------------------------------

    def get_active_alerts(self) -> list[Alert]:
        """Return all alerts that have not been acknowledged."""
        return [a for a in self._alerts if not a.acknowledged]

    def get_all_alerts(self) -> list[Alert]:
        """Return every alert (including acknowledged ones)."""
        return list(self._alerts)

    def acknowledge(self, index: int) -> bool:
        """
        Acknowledge an alert by its index in the active list.

        Returns True if the alert was found and acknowledged.
        """
        active = self.get_active_alerts()
        if 0 <= index < len(active):
            active[index].acknowledged = True
            return True
        return False

    def acknowledge_all(self) -> int:
        """Acknowledge every active alert. Returns the count acknowledged."""
        active = self.get_active_alerts()
        for alert in active:
            alert.acknowledged = True
        return len(active)

    def clear(self) -> None:
        """Remove all alerts (both active and acknowledged)."""
        self._alerts.clear()
