"""Typed records for gateways, manifests, heartbeats and commands.

Records validate their fields at construction and convert losslessly
to and from plain mappings, which is the shape the HTTP layer and the
seed generator exchange.
"""

from dataclasses import dataclass, field

ABI_VARIANTS = ("abi-v2", "abi-v3")
SLOTS = ("A", "B")
COMMAND_STATES = ("PENDING", "FLASHING", "VERIFIED", "ROLLED_BACK")


@dataclass(frozen=True)
class GatewayRecord:
    """One synthetic gateway in the fleet registry."""

    id: str
    zone: str
    hardware_abi: str
    safety_interlock: bool
    active_slot: str
    firmware: str

    def __post_init__(self):
        if not str(self.id):
            raise ValueError("gateway id is required")
        if self.hardware_abi not in ABI_VARIANTS:
            raise ValueError("unknown hardware_abi " + str(self.hardware_abi))
        if self.active_slot not in SLOTS:
            raise ValueError("unknown active_slot " + str(self.active_slot))

    @classmethod
    def from_mapping(cls, row):
        return cls(
            id=str(row["id"]),
            zone=str(row["zone"]),
            hardware_abi=str(row["hardware_abi"]),
            safety_interlock=bool(row["safety_interlock"]),
            active_slot=str(row["active_slot"]),
            firmware=str(row["firmware"]),)

    def to_dict(self):
        return {
            "id": self.id,
            "zone": self.zone,
            "hardware_abi": self.hardware_abi,
            "safety_interlock": bool(self.safety_interlock),
            "active_slot": self.active_slot,
            "firmware": self.firmware,}

    def parity_view(self, active_slot=None):
        """The long lived gateway response shape served by the API."""
        view = self.to_dict()
        if active_slot is not None:
            view["active_slot"] = active_slot
        return view


@dataclass(frozen=True)
class ManifestRecord:
    """Firmware bundle manifest admitted by the guard."""

    bundle_id: str
    version: str
    hardware_abi: tuple
    payload_sha256: str

    def __post_init__(self):
        object.__setattr__(
            self, "hardware_abi", tuple(str(entry) for entry in self.hardware_abi))
        if not str(self.bundle_id):
            raise ValueError("bundle_id is required")
        if len(str(self.payload_sha256)) != 64:
            raise ValueError("payload_sha256 must carry 64 hex characters")

    @classmethod
    def from_mapping(cls, row):
        return cls(
            bundle_id=str(row["bundle_id"]),
            version=str(row["version"]),
            hardware_abi=tuple(row["hardware_abi"]),
            payload_sha256=str(row["payload_sha256"]),)

    def to_dict(self):
        return {
            "bundle_id": self.bundle_id,
            "version": self.version,
            "hardware_abi": list(self.hardware_abi),
            "payload_sha256": self.payload_sha256,}


@dataclass(frozen=True)
class HeartbeatRecord:
    """One post flash telemetry observation."""

    gateway_id: str
    ok: bool
    watchdog_resets: int = 0

    def __post_init__(self):
        if int(self.watchdog_resets) < 0:
            raise ValueError("watchdog_resets cannot be negative")

    @classmethod
    def from_mapping(cls, row):
        return cls(
            gateway_id=str(row["gateway_id"]),
            ok=bool(row["ok"]),
            watchdog_resets=int(row.get("watchdog_resets", 0)),)

    def to_dict(self):
        return {
            "gateway_id": self.gateway_id,
            "ok": bool(self.ok),
            "watchdog_resets": int(self.watchdog_resets),}


@dataclass
class SlotCommandRecord:
    """One A/B slot switch command and its lifecycle state."""

    command_id: str
    gateway_id: str
    state: str
    origin_slot: str
    target_slot: str
    idempotency_key: str
    history: list = field(default_factory=list)

    def __post_init__(self):
        if self.state not in COMMAND_STATES:
            raise ValueError("unknown command state " + str(self.state))
        if self.origin_slot not in SLOTS or self.target_slot not in SLOTS:
            raise ValueError("command slots must be A or B")
        if self.origin_slot == self.target_slot:
            raise ValueError("origin and target slots must differ")

    @classmethod
    def from_mapping(cls, row):
        return cls(
            command_id=str(row["command_id"]),
            gateway_id=str(row["gateway_id"]),
            state=str(row["state"]),
            origin_slot=str(row["origin_slot"]),
            target_slot=str(row["target_slot"]),
            idempotency_key=str(row["idempotency_key"]),)

    def to_dict(self):
        return {
            "command_id": self.command_id,
            "gateway_id": self.gateway_id,
            "state": self.state,
            "origin_slot": self.origin_slot,
            "target_slot": self.target_slot,
            "idempotency_key": self.idempotency_key,}

    @property
    def terminal(self):
        return self.state in ("VERIFIED", "ROLLED_BACK")
