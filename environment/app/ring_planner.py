"""V1 flat broadcast planner (starting point).

Sends firmware to the whole fleet in one wave. The evolution task
replaces this with interlock-aware canary rings.
"""

from __future__ import annotations

DEFAULT_FRACTIONS = (0.05, 0.25, 1.0)


def plan_waves(
    gateways: list[dict], fractions: tuple[float, ...] = DEFAULT_FRACTIONS
) -> dict:
    """V1 behaviour: one flat wave containing every gateway."""
    del fractions
    ids = [g["id"] for g in sorted(gateways, key=lambda g: g["id"])]
    return {
        "waves": [ids],
        "quotas": [len(ids)],
        "deferred": [],
        "eligible_total": len(ids),
    }
