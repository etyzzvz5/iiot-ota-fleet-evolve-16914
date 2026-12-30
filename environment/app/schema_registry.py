"""Payload schema versions for gateway records.

Version 1 payloads used abbreviated keys from the first controller.
Version 2 is the current long form. Migration is a pure mapping
rewrite, and validation reports the first structural problem found.
"""

from environment.app.models import ABI_VARIANTS

SUPPORTED_VERSIONS = (1, 2)
_V1_KEYS = {
    "gw": "id",
    "zone": "zone",
    "abi": "hardware_abi",
    "lock": "safety_interlock",
    "slot": "active_slot",
    "fw": "firmware",}
_V2_KEYS = ("id", "zone", "hardware_abi", "safety_interlock", "active_slot", "firmware")


def supported_versions():
    """Schema versions this controller can read."""
    return list(SUPPORTED_VERSIONS)


def describe_schema(version):
    """Field list for one schema version."""
    if int(version) == 1:
        return {"version": 1, "fields": sorted(_V1_KEYS)}
    if int(version) == 2:
        return {"version": 2, "fields": list(_V2_KEYS)}
    raise ValueError("unsupported schema version " + str(version))


def migrate_payload(payload, from_version):
    """Rewrite a gateway payload into the current version 2 shape."""
    if int(from_version) == 2:
        return {key: payload[key] for key in _V2_KEYS}
    if int(from_version) == 1:
        return {_V1_KEYS[key]: payload[key] for key in _V1_KEYS}
    raise ValueError("unsupported schema version " + str(from_version))


def validate_payload(payload, version):
    """True when a payload carries every field of its schema version."""
    fields = describe_schema(version)["fields"]
    if any(field not in payload for field in fields):
        return False
    if int(version) == 2:
        if payload["hardware_abi"] not in ABI_VARIANTS:
            return False
        if payload["active_slot"] not in ("A", "B"):
            return False
    return True


def downgrade_payload(payload):
    """Rewrite a version 2 gateway payload into version 1 keys."""
    reverse = {value: key for key, value in _V1_KEYS.items()}
    return {reverse[key]: payload[key] for key in _V2_KEYS}
