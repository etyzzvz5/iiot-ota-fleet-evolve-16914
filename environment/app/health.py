"""Component health registry for the controller.

Checks are small callables returning a status mapping. The registry
folds them into one status where down outranks degraded, which
outranks ok, and a raising check reports down with its detail.
"""

_RANK = {"ok": 0, "degraded": 1, "down": 2}


class HealthRegistry:
    """Named health checks with worst status folding."""

    def __init__(self):
        self._checks = {}

    def register(self, name, check):
        """Register a check callable under a stable name."""
        self._checks[str(name)] = check
        return check

    def names(self):
        """Registered check names in registration order."""
        return list(self._checks)

    def run(self):
        """Execute every check and fold the results."""
        results = {}
        worst = "ok"
        for name, check in self._checks.items():
            try:
                outcome = dict(check())
                status = str(outcome.get("status", "ok"))
                if status not in _RANK:
                    status = "degraded"
                    outcome["status"] = status
            except Exception as exc:
                outcome = {"status": "down", "detail": str(exc)}
                status = "down"
            results[name] = outcome
            if _RANK[status] > _RANK[worst]:
                worst = status
        return {"status": worst, "checks": results}


def fleet_check(index):
    """Check factory reporting fleet index depth."""
    def check():
        stats = index.stats()
        status = "ok" if stats["gateways"] > 0 else "degraded"
        return {"status": status, "gateways": stats["gateways"],
                "eligible": stats["eligible"]}

    return check


def cache_check(cache, capacity):
    """Check factory reporting cache residency against capacity."""
    def check():
        stats = cache.stats()
        entries = int(stats.get("entries", 0))
        status = "ok" if entries <= int(capacity) else "degraded"
        return {"status": status, "entries": entries, "capacity": int(capacity)}

    return check


def watcher_check(watcher):
    """Check factory reporting ring promotion state."""
    def check():
        stats = watcher.stats()
        status = "degraded" if stats["halted"] else "ok"
        return {
            "status": status,
            "halted": stats["halted"],
            "samples": stats["samples"],}

    return check


def default_registry(index, cache, watcher, capacity=5000):
    """Registry wired with fleet, cache and watcher checks."""
    registry = HealthRegistry()
    registry.register("fleet", fleet_check(index))
    registry.register("cache", cache_check(cache, capacity))
    registry.register("watcher", watcher_check(watcher))
    return registry
