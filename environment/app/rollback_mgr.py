"""V1 slot-switch registry (starting point).

Accepts any state move and issues a fresh command per call. The
evolution task adds the FSM, idempotency, and atomic slot effects.
"""

from __future__ import annotations

STATES = ("PENDING", "FLASHING", "VERIFIED", "ROLLED_BACK")


class InvalidTransition(Exception):
    """Raised when a slot-switch command attempts an illegal FSM move."""


class RollbackManager:
    """V1 registry without FSM or idempotency guarantees."""

    def __init__(self, gateways: list[dict]) -> None:
        self._slots = {g["id"]: g.get("active_slot", "A") for g in gateways}
        self._commands: dict[str, dict] = {}
        self._sequence = 0

    def active_slot(self, gateway_id: str) -> str:
        return self._slots[gateway_id]

    def begin(self, gateway_id: str, idempotency_key: str) -> dict:
        if gateway_id not in self._slots:
            raise KeyError(gateway_id)
        self._sequence += 1
        origin = self._slots[gateway_id]
        command = {
            "command_id": f"cmd-{self._sequence:04d}",
            "gateway_id": gateway_id,
            "state": "PENDING",
            "origin_slot": origin,
            "target_slot": "B" if origin == "A" else "A",
            "idempotency_key": idempotency_key,
        }
        self._commands[command["command_id"]] = command
        return dict(command)

    def transition(self, command_id: str, to_state: str) -> dict:
        command = self._commands[command_id]
        command["state"] = to_state
        return dict(command)

    def command(self, command_id: str) -> dict:
        return dict(self._commands[command_id])

    def commands(self) -> list[dict]:
        return [dict(c) for c in self._commands.values()]
