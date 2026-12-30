"""Field validation shared by the HTTP layer and diagnostics.

Validators return normalised values and raise ValidationError with the
offending field name, so callers never re-check shapes by hand.
"""

import re

from environment.app.errors import ValidationError

_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_ABI_VARIANTS = ("abi-v2", "abi-v3")


def require_identifier(value, field):
    """Trim and validate a machine identifier string."""
    if not isinstance(value, str):
        raise ValidationError(field, field + " must be a string")
    text = value.strip()
    if not text or not _IDENTIFIER.match(text):
        raise ValidationError(field, field + " is not a valid identifier")
    return text


def require_gateway_id(value):
    """Validate a gateway identifier such as gw-0001."""
    return require_identifier(value, "gateway_id")


def require_nonnegative_int(value, field):
    """Validate a whole number that may be zero but never negative."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(field, field + " must be an integer")
    if value < 0:
        raise ValidationError(field, field + " cannot be negative")
    return int(value)


def require_positive_int(value, field):
    """Validate a whole number of at least one."""
    number = require_nonnegative_int(value, field)
    if number < 1:
        raise ValidationError(field, field + " must be positive")
    return number


def normalize_abi(value):
    """Normalise a hardware ABI label to its canonical spelling."""
    if not isinstance(value, str):
        raise ValidationError("hardware_abi", "hardware_abi must be a string")
    text = value.strip().lower().replace("_", "-")
    if text not in _ABI_VARIANTS:
        raise ValidationError("hardware_abi", "unknown hardware_abi " + text)
    return text


def require_slot(value):
    """Validate an A/B slot label."""
    text = str(value).strip().upper()
    if text not in ("A", "B"):
        raise ValidationError("active_slot", "active_slot must be A or B")
    return text


def clamp_rate(value):
    """Clamp a rate into the unit interval with four decimal places."""
    return round(min(max(float(value), 0.0), 1.0), 4)


def require_fraction(value, field="fraction"):
    """Validate one rollout fraction inside (0, 1]."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError(field, field + " must be a number")
    number = float(value)
    if number != number or number <= 0.0 or number > 1.0:
        raise ValidationError(field, field + " must sit inside (0, 1]")
    return number


def validate_heartbeat_payload(payload):
    """Normalise a heartbeat request mapping."""
    if not isinstance(payload, dict):
        raise ValidationError("body", "heartbeat payload must be an object")
    return {
        "gateway_id": require_gateway_id(payload.get("gateway_id")),
        "ok": bool(payload.get("ok")),
        "watchdog_resets": require_nonnegative_int(
            payload.get("watchdog_resets", 0), "watchdog_resets"),}
