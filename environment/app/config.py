"""Service configuration for the OTA fleet controller.

Configuration arrives from environment variables in the Compose stack
and from named profiles for local runs. Values are validated once at
construction so downstream modules can trust ranges and ordering.
"""

from dataclasses import dataclass, replace

DEFAULT_FRACTIONS = (0.05, 0.25, 1.0)


@dataclass(frozen=True)
class ServiceConfig:
    """Validated runtime settings for one controller process."""

    host: str = "0.0.0.0"
    port: int = 8080
    cache_capacity: int = 5000
    cache_ttl_seconds: int = 3600
    failure_rate_limit: float = 0.04
    min_samples: int = 10
    watchdog_reset_limit: int = 10
    wave_fractions: tuple = DEFAULT_FRACTIONS
    request_timeout_seconds: int = 5
    retry_after_seconds: int = 2

    def __post_init__(self):
        if not (1 <= int(self.port) <= 65535):
            raise ValueError("port must be inside 1..65535")
        if int(self.cache_capacity) < 1:
            raise ValueError("cache_capacity must be positive")
        if int(self.cache_ttl_seconds) < 0:
            raise ValueError("cache_ttl_seconds cannot be negative")
        if not (0.0 < float(self.failure_rate_limit) < 1.0):
            raise ValueError("failure_rate_limit must sit inside (0, 1)")
        if int(self.min_samples) < 1:
            raise ValueError("min_samples must be positive")
        if int(self.watchdog_reset_limit) < 1:
            raise ValueError("watchdog_reset_limit must be positive")
        fractions = tuple(float(value) for value in self.wave_fractions)
        if not fractions or fractions[-1] != 1.0:
            raise ValueError("wave_fractions must end at 1.0")
        if any(value <= 0.0 or value > 1.0 for value in fractions):
            raise ValueError("wave_fractions must sit inside (0, 1]")
        if list(fractions) != sorted(set(fractions)):
            raise ValueError("wave_fractions must strictly increase")
        object.__setattr__(self, "wave_fractions", fractions)

    def as_dict(self):
        """JSON ready view of the settings."""
        return {
            "host": self.host,
            "port": int(self.port),
            "cache_capacity": int(self.cache_capacity),
            "cache_ttl_seconds": int(self.cache_ttl_seconds),
            "failure_rate_limit": float(self.failure_rate_limit),
            "min_samples": int(self.min_samples),
            "watchdog_reset_limit": int(self.watchdog_reset_limit),
            "wave_fractions": list(self.wave_fractions),
            "request_timeout_seconds": int(self.request_timeout_seconds),
            "retry_after_seconds": int(self.retry_after_seconds),}

    def with_overrides(self, **changes):
        """Copy with named settings replaced and revalidated."""
        known = set(self.as_dict())
        unknown = sorted(set(changes) - known)
        if unknown:
            raise ValueError("unknown config keys: " + ",".join(unknown))
        return replace(self, **changes)


_PROFILES = {
    "local": {"port": 8080, "cache_capacity": 500},
    "staging": {"port": 8080, "cache_capacity": 2000, "min_samples": 20},
    "production": {"port": 8080, "cache_capacity": 10000, "cache_ttl_seconds": 7200},}


def profile_names():
    """Named configuration profiles in sorted order."""
    return sorted(_PROFILES)


def config_for_profile(name):
    """Build the configuration for a named profile."""
    if name not in _PROFILES:
        raise ValueError("unknown profile " + str(name))
    return ServiceConfig(**_PROFILES[name])


def _env_int(source, key, fallback):
    raw = source.get(key)
    if raw is None or raw == "":
        return fallback
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(key + " must be an integer") from exc


def _env_float(source, key, fallback):
    raw = source.get(key)
    if raw is None or raw == "":
        return fallback
    try:
        return float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(key + " must be a number") from exc


def config_from_env(env):
    """Read OTA prefixed settings from an environment mapping."""
    source = dict(env or {})
    defaults = ServiceConfig()
    fractions_raw = source.get("OTA_WAVE_FRACTIONS")
    if fractions_raw:
        fractions = tuple(float(part) for part in str(fractions_raw).split(","))
    else:
        fractions = defaults.wave_fractions
    return ServiceConfig(
        host=source.get("API_HOST") or defaults.host,
        port=_env_int(source, "API_PORT", defaults.port),
        cache_capacity=_env_int(source, "OTA_CACHE_CAPACITY", defaults.cache_capacity),
        cache_ttl_seconds=_env_int(
            source, "OTA_CACHE_TTL_SECONDS", defaults.cache_ttl_seconds),
        failure_rate_limit=_env_float(
            source, "OTA_FAILURE_RATE_LIMIT", defaults.failure_rate_limit),
        min_samples=_env_int(source, "OTA_MIN_SAMPLES", defaults.min_samples),
        watchdog_reset_limit=_env_int(
            source, "OTA_WATCHDOG_RESET_LIMIT", defaults.watchdog_reset_limit),
        wave_fractions=fractions,
        request_timeout_seconds=_env_int(
            source, "OTA_REQUEST_TIMEOUT_SECONDS", defaults.request_timeout_seconds),
        retry_after_seconds=_env_int(
            source, "OTA_RETRY_AFTER_SECONDS", defaults.retry_after_seconds),)
