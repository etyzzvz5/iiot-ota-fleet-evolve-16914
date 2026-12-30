"""Rate limiting primitives for dispatch and heartbeat intake.

A token bucket shapes steady dispatch traffic while a sliding window
limiter caps per gateway heartbeat bursts. Both accept an injected
clock so behaviour stays deterministic under diagnostics.
"""

import time
from collections import defaultdict, deque


class TokenBucket:
    """Classic token bucket with continuous refill."""

    def __init__(self, capacity, refill_per_second, clock=None):
        if int(capacity) < 1:
            raise ValueError("capacity must be positive")
        if float(refill_per_second) <= 0:
            raise ValueError("refill_per_second must be positive")
        self.capacity = float(capacity)
        self.refill_per_second = float(refill_per_second)
        self.clock = clock or time.monotonic
        self._tokens = float(capacity)
        self._updated = float(self.clock())
        self.allowed = 0
        self.denied = 0

    def _refill(self):
        now = float(self.clock())
        elapsed = max(0.0, now - self._updated)
        self._tokens = min(
            self.capacity, self._tokens + elapsed * self.refill_per_second)
        self._updated = now

    def allow(self, cost=1.0):
        """Consume tokens when available; True when the call may proceed."""
        self._refill()
        if self._tokens >= float(cost):
            self._tokens -= float(cost)
            self.allowed += 1
            return True
        self.denied += 1
        return False

    def available(self):
        """Tokens currently in the bucket."""
        self._refill()
        return round(self._tokens, 4)

    def stats(self):
        return {
            "capacity": self.capacity,
            "available": self.available(),
            "allowed": self.allowed,
            "denied": self.denied,}


class SlidingWindowLimiter:
    """Per key sliding window request limiter."""

    def __init__(self, limit, window_seconds, clock=None):
        if int(limit) < 1:
            raise ValueError("limit must be positive")
        if float(window_seconds) <= 0:
            raise ValueError("window_seconds must be positive")
        self.limit = int(limit)
        self.window_seconds = float(window_seconds)
        self.clock = clock or time.monotonic
        self._hits = defaultdict(deque)
        self.allowed = 0
        self.denied = 0

    def _prune(self, key, now):
        hits = self._hits[key]
        cutoff = now - self.window_seconds
        while hits and hits[0] <= cutoff:
            hits.popleft()
        return hits

    def allow(self, key):
        """Record a hit when the key is inside its window budget."""
        now = float(self.clock())
        hits = self._prune(str(key), now)
        if len(hits) < self.limit:
            hits.append(now)
            self.allowed += 1
            return True
        self.denied += 1
        return False

    def remaining(self, key):
        """Hits left in the current window for a key."""
        now = float(self.clock())
        return max(0, self.limit - len(self._prune(str(key), now)))

    def stats(self):
        return {
            "limit": self.limit,
            "window_seconds": self.window_seconds,
            "tracked_keys": len(self._hits),
            "allowed": self.allowed,
            "denied": self.denied,}
