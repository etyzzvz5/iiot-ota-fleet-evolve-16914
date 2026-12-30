"""A/B slot switch command registry.

Each gateway boots from one of two firmware slots. A slot switch command
moves through PENDING, FLASHING and then VERIFIED or ROLLED_BACK, and the
registry tracks the active slot per gateway alongside issued commands.
"""

from __future__ import annotations

STATES = ("PENDING", "FLASHING", "VERIFIED", "ROLLED_BACK")
TERMINAL_STATES = ("VERIFIED", "ROLLED_BACK")
SLOTS = ("A", "B")


class InvalidTransition(Exception):
    """Raised when a slot switch command attempts an illegal move."""


def other_slot(slot):
    """The standby slot paired with an active slot label."""
    return "B" if slot == "A" else "A"


def is_terminal(state):
    """True for command states that accept no further moves."""
    return state in TERMINAL_STATES


class RollbackManager:
    """Registry of slot switch commands for a gateway fleet."""

    def __init__(self, gateways):
        self._slots = {
            str(gateway["id"]): gateway.get("active_slot", "A")
            for gateway in gateways
        }
        self._commands = {}
        self._sequence = 0

    def active_slot(self, gateway_id):
        """Currently active firmware slot for a gateway."""
        return self._slots[gateway_id]

    def slot_map(self):
        """Snapshot of active slots keyed by gateway identifier."""
        return dict(sorted(self._slots.items()))

    def begin(self, gateway_id, idempotency_key):
        """Open a slot switch command for a gateway."""
        if gateway_id not in self._slots:
            raise KeyError(gateway_id)
        self._sequence += 1
        origin = self._slots[gateway_id]
        command = {
            "command_id": "cmd-%04d" % self._sequence,
            "gateway_id": gateway_id,
            "state": "PENDING",
            "origin_slot": origin,
            "target_slot": other_slot(origin),
            "idempotency_key": idempotency_key,
        }
        self._commands[command["command_id"]] = command
        return dict(command)

    def transition(self, command_id, to_state):
        """Move a command to a new state and return its record."""
        command = self._commands[command_id]
        command["state"] = to_state
        return dict(command)

    def command(self, command_id):
        """One command record by identifier."""
        return dict(self._commands[command_id])

    def commands(self):
        """All command records in issue order."""
        return [dict(command) for command in self._commands.values()]

    def commands_for(self, gateway_id):
        """Command records issued for one gateway."""
        return [
            dict(command)
            for command in self._commands.values()
            if command["gateway_id"] == gateway_id
        ]

    def state_counts(self):
        """Command counts per lifecycle state."""
        counts = {state: 0 for state in STATES}
        for command in self._commands.values():
            if command["state"] in counts:
                counts[command["state"]] += 1
        return counts

    def summary(self):
        """Registry snapshot for diagnostics and reports."""
        slots = {"A": 0, "B": 0}
        for slot in self._slots.values():
            if slot in slots:
                slots[slot] += 1
        return {
            "gateways": len(self._slots),
            "commands": len(self._commands),
            "states": self.state_counts(),
            "active_slots": slots,
        }
