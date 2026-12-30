"""Deterministic synthetic fleet seed (seed=516914).

Generates 320 gateways across 8 zones with a fixed PRNG stream so the
fleet, its interlock set, and its SHA-256 digest reproduce byte for
byte on every machine. All identifiers are synthetic.
"""

from __future__ import annotations

import hashlib
import json
import random
from collections import Counter

SEED = 516914
GATEWAY_COUNT = 320
ZONE_COUNT = 8
ABI_VARIANTS = ("abi-v2", "abi-v3")
BASE_FIRMWARE = "1.4.0"


def generate_fleet(seed=SEED, count=GATEWAY_COUNT):
    """Return the deterministic synthetic gateway fleet."""
    rng = random.Random(seed)
    fleet = []
    for index in range(count):
        fleet.append(
            {
                "id": "gw-%04d" % (index + 1),
                "zone": "zone-%d" % (index % ZONE_COUNT + 1),
                "hardware_abi": ABI_VARIANTS[rng.randrange(len(ABI_VARIANTS))],
                "safety_interlock": rng.random() < 0.12,
                "active_slot": "A" if rng.random() < 0.5 else "B",
                "firmware": BASE_FIRMWARE,})
    return fleet


def fleet_digest(fleet):
    """SHA-256 of the canonical fleet encoding."""
    payload = json.dumps(fleet, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def summarise_fleet(fleet):
    """Counts by zone, ABI variant, slot and interlock flag."""
    zones = Counter(gateway["zone"] for gateway in fleet)
    abis = Counter(gateway["hardware_abi"] for gateway in fleet)
    slots = Counter(gateway["active_slot"] for gateway in fleet)
    return {
        "gateways": len(fleet),
        "zones": {zone: zones[zone] for zone in sorted(zones)},
        "hardware_abi": {abi: abis[abi] for abi in sorted(abis)},
        "active_slots": {slot: slots.get(slot, 0) for slot in ("A", "B")},
        "safety_interlock": sum(
            1 for gateway in fleet if gateway["safety_interlock"]),
        "digest": fleet_digest(fleet),}


def zone_members(fleet, zone):
    """Gateway identifiers belonging to one zone, in fleet order."""
    return [gateway["id"] for gateway in fleet if gateway["zone"] == zone]


def interlocked_ids(fleet):
    """Identifiers of gateways carrying the safety interlock flag."""
    return [gateway["id"] for gateway in fleet if gateway["safety_interlock"]]


def validate_fleet(fleet):
    """Structural checks over a fleet record list; returns problem strings."""
    problems = []
    seen = set()
    for gateway in fleet:
        gateway_id = gateway.get("id")
        if gateway_id in seen:
            problems.append("duplicate gateway " + str(gateway_id))
        seen.add(gateway_id)
        if gateway.get("hardware_abi") not in ABI_VARIANTS:
            problems.append("unknown abi for " + str(gateway_id))
        if gateway.get("active_slot") not in ("A", "B"):
            problems.append("unknown slot for " + str(gateway_id))
        if not str(gateway.get("zone", "")).startswith("zone-"):
            problems.append("unknown zone for " + str(gateway_id))
    return problems


if __name__ == "__main__":
    seeded = generate_fleet()
    print("gateways=%d digest=%s" % (len(seeded), fleet_digest(seeded)))
