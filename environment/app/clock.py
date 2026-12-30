"""Time helpers for telemetry windows and rollout scheduling.

Epoch seconds are the single time unit across the controller. Window
membership is lower exclusive and upper inclusive, matching the
heartbeat aggregation queries in the repository module.
"""

import datetime


class SystemClock:
    """Wall clock source for production runs."""

    def epoch_seconds(self):
        return int(datetime.datetime.now(datetime.timezone.utc).timestamp())


class ManualClock:
    """Deterministic clock for diagnostics and unit level checks."""

    def __init__(self, start_epoch):
        self._now = float(start_epoch)

    def epoch_seconds(self):
        return int(self._now)

    def advance(self, seconds):
        if float(seconds) < 0:
            raise ValueError("a manual clock only moves forward")
        self._now += float(seconds)
        return self._now

    def set_epoch(self, epoch):
        self._now = float(epoch)
        return self._now


def window_bounds(end_epoch, window_seconds):
    """(lower, upper) bounds of the window ending at an epoch."""
    upper = int(end_epoch)
    return upper - int(window_seconds), upper


def in_window(event_epoch, end_epoch, window_seconds):
    """True when an event sits inside (end - window, end]."""
    lower, upper = window_bounds(end_epoch, window_seconds)
    return lower < int(event_epoch) <= upper


def bucket_start(epoch, bucket_seconds):
    """Start epoch of the fixed width bucket containing an epoch."""
    width = int(bucket_seconds)
    if width < 1:
        raise ValueError("bucket_seconds must be positive")
    return (int(epoch) // width) * width


def bucket_range(start_epoch, end_epoch, bucket_seconds):
    """Bucket starts covering a span, inclusive at both ends."""
    first = bucket_start(start_epoch, bucket_seconds)
    last = bucket_start(end_epoch, bucket_seconds)
    width = int(bucket_seconds)
    return list(range(first, last + 1, width))


def age_seconds(event_epoch, now_epoch):
    """Whole seconds between an event and a reference epoch."""
    return int(now_epoch) - int(event_epoch)


def format_epoch(epoch):
    """ISO 8601 UTC rendering with a trailing Z designator."""
    moment = datetime.datetime.fromtimestamp(int(epoch), datetime.timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")
