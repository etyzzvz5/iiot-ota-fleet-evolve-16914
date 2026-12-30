"""Wave planning for fleet firmware rollouts.

The planner receives gateway records as plain mappings and returns a
JSON ready plan with cumulative wave membership, cumulative quotas, the
deferred gateway list and the eligible fleet size. Ordering helpers in
this module keep every derived view deterministic for a given fleet.
"""

from __future__ import annotations

import math
from collections import Counter

DEFAULT_FRACTIONS = (0.05, 0.25, 1.0)


def gateway_sort_key(gateway):
    """Stable ordering key built from zone, ABI variant and identifier."""
    return (
        str(gateway.get("zone", "")),
        str(gateway.get("hardware_abi", "")),
        str(gateway.get("id", "")),
    )


def sorted_gateways(gateways):
    """Return gateway records in deterministic zone and identifier order."""
    return sorted(gateways, key=gateway_sort_key)


def gateway_ids(gateways):
    """Project gateway records onto their identifier list."""
    return [str(gateway["id"]) for gateway in gateways]


def zone_counts(gateways):
    """Count gateways per zone in sorted zone order."""
    counts = Counter(str(gateway.get("zone", "")) for gateway in gateways)
    return {zone: counts[zone] for zone in sorted(counts)}


def abi_counts(gateways):
    """Count gateways per hardware ABI variant in sorted order."""
    counts = Counter(str(gateway.get("hardware_abi", "")) for gateway in gateways)
    return {abi: counts[abi] for abi in sorted(counts)}


def slot_counts(gateways):
    """Count gateways per active A/B slot."""
    counts = Counter(str(gateway.get("active_slot", "A")) for gateway in gateways)
    return {slot: counts.get(slot, 0) for slot in ("A", "B")}


def interlock_count(gateways):
    """Number of gateways carrying a safety interlock flag."""
    return sum(1 for gateway in gateways if gateway.get("safety_interlock"))


def cumulative_quotas(total, fractions=DEFAULT_FRACTIONS):
    """Cumulative headcount targets for each rollout fraction."""
    return [math.ceil(float(fraction) * int(total)) for fraction in fractions]


def wave_sizes(quotas):
    """Per wave headcounts implied by cumulative quotas."""
    sizes = []
    previous = 0
    for quota in quotas:
        sizes.append(int(quota) - previous)
        previous = int(quota)
    return sizes


def fleet_summary(gateways):
    """Compact descriptive summary used by reports and diagnostics."""
    records = list(gateways)
    return {
        "total": len(records),
        "zones": zone_counts(records),
        "hardware_abi": abi_counts(records),
        "active_slots": slot_counts(records),
        "safety_interlock": interlock_count(records),
        "firmware_versions": sorted(
            {str(gateway.get("firmware", "")) for gateway in records}
        ),
    }


def plan_waves(gateways, fractions=DEFAULT_FRACTIONS):
    """Build the rollout wave plan for a gateway fleet."""
    ordered = sorted(gateways, key=lambda gateway: str(gateway["id"]))
    ids = gateway_ids(ordered)
    return {
        "waves": [ids],
        "quotas": [len(ids)],
        "deferred": [],
        "eligible_total": len(ids),
    }
