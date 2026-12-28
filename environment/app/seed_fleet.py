"""Deterministic synthetic fleet seed (seed=516914).

Generates 320 gateways across 8 zones with a fixed PRNG stream so the
fleet, its interlock set, and its SHA-256 digest reproduce byte for
byte on every machine. All identifiers are synthetic.
"""

from __future__ import annotations

import hashlib
import json
import random

SEED = 516914
GATEWAY_COUNT = 320
ZONE_COUNT = 8
ABI_VARIANTS = ("abi-v2", "abi-v3")


def generate_fleet(seed: int = SEED, count: int = GATEWAY_COUNT) -> list[dict]:
    """Return the deterministic synthetic gateway fleet."""
    rng = random.Random(seed)
    fleet = []
    for index in range(count):
        fleet.append(
            {
                "id": f"gw-{index + 1:04d}",
                "zone": f"zone-{index % ZONE_COUNT + 1}",
                "hardware_abi": ABI_VARIANTS[rng.randrange(len(ABI_VARIANTS))],
                "safety_interlock": rng.random() < 0.12,
                "active_slot": "A" if rng.random() < 0.5 else "B",
                "firmware": "1.4.0",
            }
        )
    return fleet


def fleet_digest(fleet: list[dict]) -> str:
    """SHA-256 of the canonical fleet encoding."""
    payload = json.dumps(fleet, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


if __name__ == "__main__":
    seeded = generate_fleet()
    print(f"gateways={len(seeded)} digest={fleet_digest(seeded)}")
