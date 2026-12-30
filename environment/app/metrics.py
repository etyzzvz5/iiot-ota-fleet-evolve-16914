"""In process metrics for requests, cache behaviour and waves.

Counters and a latency histogram feed the metrics route. Percentiles
use linear interpolation between closest ranks.
"""

import math
from collections import Counter


class CounterRegistry:
    """Named integer counters with a sorted snapshot."""

    def __init__(self):
        self._counts = Counter()

    def increment(self, name, amount=1):
        self._counts[str(name)] += int(amount)
        return self._counts[str(name)]

    def value(self, name):
        return int(self._counts.get(str(name), 0))

    def snapshot(self):
        return {name: int(self._counts[name]) for name in sorted(self._counts)}


class LatencyHistogram:
    """Millisecond latency samples with interpolated percentiles."""

    def __init__(self, capacity=4096):
        self.capacity = int(capacity)
        self._samples = []

    def record(self, milliseconds):
        self._samples.append(float(milliseconds))
        if len(self._samples) > self.capacity:
            del self._samples[: len(self._samples) - self.capacity]

    def percentile(self, share):
        if not self._samples:
            return 0.0
        ordered = sorted(self._samples)
        rank = float(share) * (len(ordered) - 1)
        lower = math.floor(rank)
        upper = math.ceil(rank)
        if lower == upper:
            return round(ordered[int(rank)], 4)
        weight = rank - lower
        return round(ordered[lower] * (1.0 - weight) + ordered[upper] * weight, 4)

    def summary(self):
        if not self._samples:
            return {"count": 0, "p50_ms": 0.0, "p95_ms": 0.0, "max_ms": 0.0}
        return {
            "count": len(self._samples),
            "p50_ms": self.percentile(0.5),
            "p95_ms": self.percentile(0.95),
            "max_ms": round(max(self._samples), 4),
            "mean_ms": round(sum(self._samples) / len(self._samples), 4),}


class ServiceMetrics:
    """Controller level request, cache and rollout counters."""

    def __init__(self):
        self.counters = CounterRegistry()
        self.latency = LatencyHistogram()
        self.served_count = 0
        self.error_count = 0

    def record_request(self, status, milliseconds):
        self.counters.increment("requests")
        self.counters.increment("status_%d" % int(status))
        self.latency.record(milliseconds)
        if int(status) < 400:
            self.served_count += 1
        else:
            self.error_count += 1

    def record_cache(self, hit):
        self.counters.increment("cache_hits" if hit else "cache_misses")

    def record_wave(self, gateways):
        self.counters.increment("waves_dispatched")
        self.counters.increment("gateways_dispatched", int(gateways))

    def record_heartbeat(self, ok):
        self.counters.increment("heartbeats")
        if not ok:
            self.counters.increment("heartbeat_failures")

    def snapshot(self):
        total = self.counters.value("requests")
        hits = self.counters.value("cache_hits")
        misses = self.counters.value("cache_misses")
        lookups = hits + misses
        return {
            "counters": self.counters.snapshot(),
            "latency": self.latency.summary(),
            "served_count": self.served_count,
            "error_count": self.error_count,
            "error_rate": round(self.error_count / total, 4) if total else 0.0,
            "cache_hit_rate": round(hits / lookups, 4) if lookups else 0.0,}
