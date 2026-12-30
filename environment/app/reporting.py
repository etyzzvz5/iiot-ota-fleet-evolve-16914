"""Rollout telemetry rollups and rendering helpers.

Heartbeat outcomes roll up by hour bucket and zone so operators can
see where a ring is healthy before promotion decisions are taken.
"""

import csv
import io
import json
from collections import Counter, defaultdict

from environment.app.clock import bucket_start


class RolloutRollup:
    """Hourly heartbeat outcome aggregation."""

    def __init__(self, bucket_seconds=3600):
        self.bucket_seconds = int(bucket_seconds)
        self._buckets = defaultdict(
            lambda: {"samples": 0, "failures": 0, "watchdog_resets": 0})
        self._zones = Counter()
        self._zone_failures = Counter()
        self.total = 0

    def record(self, zone, ok, epoch, watchdog_resets=0):
        """Fold one heartbeat outcome into the rollup."""
        bucket = bucket_start(epoch, self.bucket_seconds)
        row = self._buckets[bucket]
        row["samples"] += 1
        row["watchdog_resets"] += int(watchdog_resets)
        if not ok:
            row["failures"] += 1
            self._zone_failures[str(zone)] += 1
        self._zones[str(zone)] += 1
        self.total += 1
        return bucket

    def hourly(self):
        """Bucket rows in epoch order with failure rates."""
        rows = []
        for bucket in sorted(self._buckets):
            row = self._buckets[bucket]
            rows.append(
                {
                    "bucket_start": bucket,
                    "samples": row["samples"],
                    "failures": row["failures"],
                    "failure_rate": round(row["failures"] / row["samples"], 4)
                    if row["samples"]
                    else 0.0,
                    "watchdog_resets": row["watchdog_resets"],})
        return rows

    def zone_mix(self):
        """Per zone sample and failure counts."""
        return {
            zone: {
                "samples": self._zones[zone],
                "failures": self._zone_failures.get(zone, 0),}
            for zone in sorted(self._zones)}

    def summary(self):
        """Rollup totals across every bucket."""
        failures = sum(row["failures"] for row in self._buckets.values())
        resets = sum(row["watchdog_resets"] for row in self._buckets.values())
        return {
            "samples": self.total,
            "failures": failures,
            "failure_rate": round(failures / self.total, 4) if self.total else 0.0,
            "watchdog_resets": resets,
            "buckets": len(self._buckets),
            "zones": len(self._zones),}


def render_csv(rows, fields):
    """Render mapping rows as CSV text with a header line."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(fields), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({field: row.get(field, "") for field in fields})
    return buffer.getvalue()


def render_json(payload):
    """Pretty JSON rendering for operator reports."""
    return json.dumps(payload, indent=2, sort_keys=True)


def top_zones(zone_mix, limit=3):
    """Zones with the most samples, ties broken by zone label."""
    ranked = sorted(
        zone_mix.items(), key=lambda item: (-item[1]["samples"], item[0]))
    return [(zone, row["samples"]) for zone, row in ranked[: int(limit)]]
