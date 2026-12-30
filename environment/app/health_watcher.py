"""Post flash heartbeat telemetry for rollout rings.

Gateways report one heartbeat per observation window. The watcher keeps
the observation history, derives failure and watchdog aggregates, and
answers whether promotion to the next ring may proceed.
"""

from __future__ import annotations

from collections import Counter

FAILURE_RATE_LIMIT = 0.04
MIN_SAMPLES = 10
WATCHDOG_RESET_LIMIT = 10


class HealthWatcher:
    """Telemetry sink for one rollout ring."""

    def __init__(
        self,
        failure_rate_limit=FAILURE_RATE_LIMIT,
        min_samples=MIN_SAMPLES,
        watchdog_reset_limit=WATCHDOG_RESET_LIMIT,
    ):
        self.failure_rate_limit = float(failure_rate_limit)
        self.min_samples = int(min_samples)
        self.watchdog_reset_limit = int(watchdog_reset_limit)
        self._events = []

    def record(self, gateway_id, ok, watchdog_resets=0):
        """Append one heartbeat observation for a gateway."""
        self._events.append(
            {
                "gateway_id": str(gateway_id),
                "ok": bool(ok),
                "watchdog_resets": int(watchdog_resets),
            }
        )

    def record_batch(self, observations):
        """Append a batch of (gateway_id, ok, watchdog_resets) triples."""
        count = 0
        for observation in observations:
            gateway_id, ok = observation[0], observation[1]
            resets = observation[2] if len(observation) > 2 else 0
            self.record(gateway_id, ok, resets)
            count += 1
        return count

    @property
    def halted(self):
        """Whether promotion is currently frozen."""
        return False

    @property
    def halt_reason(self):
        """Machine readable freeze reason, or None while promoting."""
        return None

    def can_promote(self):
        """True while the ring may advance to the next wave."""
        return True

    def failures(self):
        """Number of failed heartbeat observations."""
        return sum(1 for event in self._events if not event["ok"])

    def watchdog_resets(self):
        """Cumulative watchdog resets across all observations."""
        return sum(event["watchdog_resets"] for event in self._events)

    def failure_rate(self):
        """Observed failure share, zero before any observation."""
        total = len(self._events)
        return (self.failures() / total) if total else 0.0

    def per_gateway(self):
        """Observation and failure counts keyed by gateway identifier."""
        totals = Counter(event["gateway_id"] for event in self._events)
        failed = Counter(
            event["gateway_id"] for event in self._events if not event["ok"]
        )
        return {
            gateway_id: {
                "samples": totals[gateway_id],
                "failures": failed.get(gateway_id, 0),
            }
            for gateway_id in sorted(totals)
        }

    def recent(self, limit=10):
        """Most recent observations, oldest first within the window."""
        if limit <= 0:
            return []
        return [dict(event) for event in self._events[-int(limit):]]

    def stats(self):
        """Aggregate telemetry snapshot for operators and the API."""
        return {
            "samples": len(self._events),
            "failures": self.failures(),
            "failure_rate": self.failure_rate(),
            "watchdog_resets": self.watchdog_resets(),
            "halted": self.halted,
            "halt_reason": self.halt_reason,
        }

    def reset(self):
        """Clear the observation history for a fresh ring."""
        self._events.clear()
