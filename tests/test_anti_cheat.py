"""Shortcut-resistance checks: partial or stub solutions must fail.

These tests re-assert the coupled invariants from a second angle so a
solution that special-cases the main suite still has to implement the
real planner, gate, watcher, and rollback semantics.
"""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "environment"))

from app.health_watcher import HealthWatcher  # noqa: E402
from app.manifest_guard import (  # noqa: E402
    ManifestRejected,
    canonical_manifest_bytes,
    ed25519_public_key,
    ed25519_sign,
    verify_manifest,
)
from app.ring_planner import plan_waves  # noqa: E402
from app.rollback_mgr import InvalidTransition, RollbackManager  # noqa: E402
from app.seed_fleet import generate_fleet  # noqa: E402


class ShortcutResistanceTests(unittest.TestCase):
    def test_planner_on_unseen_fleet_shape(self):
        fleet = [
            {"id": f"node-{i:03d}", "zone": f"z{i % 3}",
             "hardware_abi": "abi-v2", "safety_interlock": i % 7 == 0,
             "active_slot": "A", "firmware": "1.4.0"}
            for i in range(97)
        ]
        plan = plan_waves(fleet)
        scheduled = {gid for wave in plan["waves"] for gid in wave}
        self.assertTrue(
            all(not g["safety_interlock"] for g in fleet if g["id"] in scheduled)
        )
        self.assertEqual(len(scheduled), plan["eligible_total"])

    def test_signature_from_other_key_rejected(self):
        manifest = {
            "bundle_id": "fw-2.0.0", "version": "2.0.0",
            "hardware_abi": ["abi-v2"],
            "payload_sha256": "a" * 64,
        }
        other_seed = bytes(range(32, 64))
        signature = ed25519_sign(
            other_seed, canonical_manifest_bytes(manifest)
        ).hex()
        public = ed25519_public_key(bytes(range(32))).hex()
        with self.assertRaises(ManifestRejected):
            verify_manifest(manifest, signature, public, "abi-v2")

    def test_watcher_counts_only_recorded_samples(self):
        watcher = HealthWatcher()
        for i in range(10):
            watcher.record(f"gw-{i:04d}", ok=False)
        self.assertTrue(watcher.halted)
        self.assertEqual(watcher.stats()["samples"], 10)

    def test_rollback_unknown_gateway_rejected(self):
        manager = RollbackManager(generate_fleet())
        with self.assertRaises(KeyError):
            manager.begin("gw-9999", "key-x")

    def test_terminal_state_is_final(self):
        manager = RollbackManager(generate_fleet())
        command = manager.begin("gw-0001", "key-y")
        manager.transition(command["command_id"], "FLASHING")
        manager.transition(command["command_id"], "ROLLED_BACK")
        with self.assertRaises(InvalidTransition):
            manager.transition(command["command_id"], "VERIFIED")


if __name__ == "__main__":
    unittest.main()
