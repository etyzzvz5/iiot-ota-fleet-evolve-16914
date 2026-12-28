"""V1 heartbeat sink (starting point).

Records telemetry but never halts promotion. The evolution task adds
the anomaly auto-halt freeze.
"""

from __future__ import annotations

FAILURE_RATE_LIMIT = 0.04
MIN_SAMPLES = 10
WATCHDOG_RESET_LIMIT = 10


class HealthWatcher:
    """V1 telemetry sink with no halt decision."""

    def __init__(
        self,
        failure_rate_limit: float = FAILURE_RATE_LIMIT,
        min_samples: int = MIN_SAMPLES,
        watchdog_reset_limit: int = WATCHDOG_RESET_LIMIT,
    ) -> None:
        self.failure_rate_limit = failure_rate_limit
        self.min_samples = min_samples
        self.watchdog_reset_limit = watchdog_reset_limit
        self._events: list[dict] = []

    def record(self, gateway_id: str, ok: bool, watchdog_resets: int = 0) -> None:
        self._events.append(
            {"gateway_id": gateway_id, "ok": bool(ok),
             "watchdog_resets": int(watchdog_resets)}
        )

    @property
    def halted(self) -> bool:
        return False

    @property
    def halt_reason(self) -> str | None:
        return None

    def can_promote(self) -> bool:
        return True

    def stats(self) -> dict:
        total = len(self._events)
        failures = sum(1 for e in self._events if not e["ok"])
        return {
            "samples": total,
            "failures": failures,
            "failure_rate": (failures / total) if total else 0.0,
            "watchdog_resets": sum(e["watchdog_resets"] for e in self._events),
            "halted": False,
            "halt_reason": None,
        }

    def reset(self) -> None:
        self._events.clear()
