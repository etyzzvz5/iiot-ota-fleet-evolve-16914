"""Behavioural grading tests for the IIoT OTA evolution.

Run with unittest or pytest. Imports only the public module interfaces
declared in instruction.md, so any correct implementation passes.
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "environment"))

from app.api import FleetController  # noqa: E402
from app.health_watcher import HealthWatcher  # noqa: E402
from app.manifest_guard import (  # noqa: E402
    ManifestRejected,
    canonical_manifest_bytes,
    ed25519_public_key,
    ed25519_sign,
    ed25519_verify,
    verify_manifest,
)
from app.ring_planner import plan_waves  # noqa: E402
from app.rollback_mgr import InvalidTransition, RollbackManager  # noqa: E402
from app.seed_fleet import fleet_digest, generate_fleet  # noqa: E402

SEED_BYTES = bytes(range(32))


def signed_manifest(abi=("abi-v2", "abi-v3")):
    manifest = {
        "bundle_id": "fw-2.0.0",
        "version": "2.0.0",
        "hardware_abi": list(abi),
        "payload_sha256": hashlib.sha256(b"firmware-image").hexdigest(),
    }
    signature = ed25519_sign(SEED_BYTES, canonical_manifest_bytes(manifest))
    public = ed25519_public_key(SEED_BYTES)
    return manifest, signature.hex(), public.hex()


class PlannerTests(unittest.TestCase):
    def setUp(self):
        self.fleet = generate_fleet()
        self.plan = plan_waves(self.fleet)

    def test_three_cumulative_waves(self):
        self.assertEqual(len(self.plan["waves"]), 3)

    def test_quotas_exact(self):
        eligible = self.plan["eligible_total"]
        expected = [math.ceil(f * eligible) for f in (0.05, 0.25, 1.0)]
        self.assertEqual(self.plan["quotas"], expected)
        cumulative = 0
        for wave, quota in zip(self.plan["waves"], expected):
            cumulative += len(wave)
            self.assertEqual(cumulative, quota)

    def test_interlock_never_scheduled(self):
        interlocked = {g["id"] for g in self.fleet if g["safety_interlock"]}
        scheduled = {gid for wave in self.plan["waves"] for gid in wave}
        self.assertTrue(interlocked.isdisjoint(scheduled))
        self.assertEqual(set(self.plan["deferred"]), interlocked)

    def test_waves_disjoint_and_complete(self):
        scheduled = [gid for wave in self.plan["waves"] for gid in wave]
        self.assertEqual(len(scheduled), len(set(scheduled)))
        eligible = {g["id"] for g in self.fleet if not g["safety_interlock"]}
        self.assertEqual(set(scheduled), eligible)

    def test_deterministic(self):
        self.assertEqual(plan_waves(self.fleet), self.plan)
        shuffled = list(reversed(self.fleet))
        again = plan_waves(shuffled)
        self.assertEqual(
            [sorted(w) for w in again["waves"]],
            [sorted(w) for w in self.plan["waves"]],
        )

    def test_invalid_fractions_rejected(self):
        for bad in [(), (0.5, 0.25, 1.0), (0.05, 0.25), (0.0, 1.0), (1.5,)]:
            with self.assertRaises(ValueError):
                plan_waves(self.fleet, bad)


class ManifestTests(unittest.TestCase):
    def test_rfc8032_vector(self):
        public = bytes.fromhex(
            "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"
        )
        signature = bytes.fromhex(
            "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
            "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"
        )
        self.assertTrue(ed25519_verify(public, b"", signature))
        self.assertFalse(ed25519_verify(public, b"x", signature))

    def test_valid_manifest_accepted(self):
        manifest, signature, public = signed_manifest()
        accepted = verify_manifest(manifest, signature, public, "abi-v3")
        self.assertEqual(accepted["bundle_id"], "fw-2.0.0")

    def test_tampered_manifest_rejected_422(self):
        manifest, signature, public = signed_manifest()
        manifest = dict(manifest, version="9.9.9")
        with self.assertRaises(ManifestRejected) as ctx:
            verify_manifest(manifest, signature, public, "abi-v3")
        self.assertEqual(ctx.exception.status_code, 422)

    def test_abi_mismatch_rejected_422(self):
        manifest, signature, public = signed_manifest(abi=("abi-v2",))
        with self.assertRaises(ManifestRejected) as ctx:
            verify_manifest(manifest, signature, public, "abi-v3")
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(ctx.exception.reason, "abi_mismatch")

    def test_malformed_digest_and_missing_field_rejected(self):
        # Each manifest below is correctly signed, so only the targeted
        # structural check can reject it.
        manifest, _signature, public = signed_manifest()

        def sign(payload):
            return ed25519_sign(
                SEED_BYTES, canonical_manifest_bytes(payload)
            ).hex()

        bad = dict(manifest, payload_sha256="not-a-digest")
        with self.assertRaises(ManifestRejected) as ctx:
            verify_manifest(bad, sign(bad), public, "abi-v2")
        self.assertEqual(ctx.exception.reason, "payload_digest_malformed")
        incomplete = {k: v for k, v in manifest.items() if k != "version"}
        with self.assertRaises(ManifestRejected) as ctx:
            verify_manifest(incomplete, sign(incomplete), public, "abi-v2")
        self.assertEqual(ctx.exception.reason, "missing_field:version")
        empty_abi = dict(manifest, hardware_abi=[])
        with self.assertRaises(ManifestRejected) as ctx:
            verify_manifest(empty_abi, sign(empty_abi), public, "abi-v2")
        self.assertEqual(ctx.exception.reason, "abi_matrix_empty")


class WatcherTests(unittest.TestCase):
    def test_healthy_ring_promotes(self):
        watcher = HealthWatcher()
        for i in range(20):
            watcher.record(f"gw-{i:04d}", ok=True)
        self.assertTrue(watcher.can_promote())
        self.assertFalse(watcher.halted)

    def test_failure_rate_over_4pct_halts_and_latches(self):
        watcher = HealthWatcher()
        for i in range(20):
            watcher.record(f"gw-{i:04d}", ok=(i >= 2))  # 2/20 = 10% failures
        self.assertTrue(watcher.halted)
        self.assertEqual(watcher.halt_reason, "failure_rate")
        self.assertFalse(watcher.can_promote())
        for i in range(100):
            watcher.record(f"gw-{100 + i:04d}", ok=True)
        self.assertTrue(watcher.halted)  # latched
        watcher.reset()
        self.assertTrue(watcher.can_promote())

    def test_exactly_4pct_does_not_halt(self):
        watcher = HealthWatcher()
        for i in range(25):
            watcher.record(f"gw-{i:04d}", ok=(i < 24))  # final rate 1/25 = 4%
        self.assertFalse(watcher.halted)

    def test_small_sample_does_not_halt(self):
        watcher = HealthWatcher()
        watcher.record("gw-0001", ok=False)
        watcher.record("gw-0002", ok=False)
        self.assertFalse(watcher.halted)

    def test_watchdog_spike_halts(self):
        watcher = HealthWatcher()
        for i in range(5):
            watcher.record(f"gw-{i:04d}", ok=True, watchdog_resets=2)
        self.assertTrue(watcher.halted)
        self.assertEqual(watcher.halt_reason, "watchdog_spike")
        self.assertEqual(watcher.stats()["watchdog_resets"], 10)


class RollbackTests(unittest.TestCase):
    def setUp(self):
        self.fleet = generate_fleet()
        self.manager = RollbackManager(self.fleet)

    def test_verified_flips_slot(self):
        gateway = self.fleet[0]
        origin = self.manager.active_slot(gateway["id"])
        command = self.manager.begin(gateway["id"], "key-1")
        self.assertEqual(command["state"], "PENDING")
        self.manager.transition(command["command_id"], "FLASHING")
        done = self.manager.transition(command["command_id"], "VERIFIED")
        self.assertEqual(done["state"], "VERIFIED")
        self.assertNotEqual(self.manager.active_slot(gateway["id"]), origin)
        self.assertEqual(
            self.manager.active_slot(gateway["id"]), command["target_slot"]
        )

    def test_rollback_restores_slot(self):
        gateway = self.fleet[1]
        origin = self.manager.active_slot(gateway["id"])
        command = self.manager.begin(gateway["id"], "key-2")
        self.manager.transition(command["command_id"], "FLASHING")
        self.manager.transition(command["command_id"], "ROLLED_BACK")
        self.assertEqual(self.manager.active_slot(gateway["id"]), origin)

    def test_illegal_transitions_rejected(self):
        command = self.manager.begin(self.fleet[2]["id"], "key-3")
        with self.assertRaises(InvalidTransition):
            self.manager.transition(command["command_id"], "VERIFIED")
        self.manager.transition(command["command_id"], "FLASHING")
        self.manager.transition(command["command_id"], "VERIFIED")
        with self.assertRaises(InvalidTransition):
            self.manager.transition(command["command_id"], "FLASHING")

    def test_begin_idempotent_per_key(self):
        first = self.manager.begin(self.fleet[3]["id"], "same-key")
        second = self.manager.begin(self.fleet[3]["id"], "same-key")
        self.assertEqual(first["command_id"], second["command_id"])
        self.assertEqual(len(self.manager.commands()), 1)

    def test_unknown_gateway_rejected(self):
        with self.assertRaises(KeyError):
            self.manager.begin("gw-9999", "key-x")

    def test_16_concurrent_updates_consistent(self):
        targets = self.fleet[:16]
        errors = []

        def worker(gateway):
            try:
                command = self.manager.begin(gateway["id"], f"key-{gateway['id']}")
                self.manager.transition(command["command_id"], "FLASHING")
                self.manager.transition(command["command_id"], "VERIFIED")
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(g,)) for g in targets]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(self.manager.commands()), 16)
        for gateway in targets:
            self.assertNotEqual(
                self.manager.active_slot(gateway["id"]), gateway["active_slot"]
            )


class ApiParityTests(unittest.TestCase):
    def test_v1_gateways_shape(self):
        status, body = FleetController().get_gateways()
        self.assertEqual(status, 200)
        self.assertEqual(body["count"], 320)
        self.assertEqual(
            set(body["gateways"][0]),
            {"id", "zone", "hardware_abi", "safety_interlock",
             "active_slot", "firmware"},
        )

    def test_manifest_endpoint_422_before_dispatch(self):
        controller = FleetController()
        manifest, signature, public = signed_manifest(abi=("abi-v2",))
        abi_v3 = next(
            g for g in controller.gateways if g["hardware_abi"] == "abi-v3"
        )
        status, body = controller.post_manifest(
            {"gateway_id": abi_v3["id"], "manifest": manifest,
             "signature_hex": signature, "public_key_hex": public}
        )
        self.assertEqual(status, 422)
        self.assertEqual(body["error"], "abi_mismatch")

    def test_seed_reproducible(self):
        self.assertEqual(fleet_digest(generate_fleet()),
                         fleet_digest(generate_fleet()))
        self.assertEqual(len(generate_fleet()), 320)
        self.assertEqual(len({g["zone"] for g in generate_fleet()}), 8)


if __name__ == "__main__":
    unittest.main()


class IntegrationTests(unittest.TestCase):
    def test_plan_endpoint_matches_planner(self):
        controller = FleetController()
        status, body = controller.post_plan()
        self.assertEqual(status, 200)
        self.assertEqual(body["quotas"], [14, 70, 278])
        self.assertEqual([len(w) for w in body["waves"]], [14, 56, 208])

    def test_heartbeat_halt_blocks_promotion_via_api(self):
        controller = FleetController()
        body = {}
        for i in range(20):
            status, body = controller.post_heartbeat(
                {"gateway_id": f"gw-{i + 1:04d}", "ok": i >= 2}
            )
            self.assertEqual(status, 200)
        self.assertFalse(body["can_promote"])
        self.assertEqual(body["stats"]["halt_reason"], "failure_rate")

    def test_manifest_accept_path_via_api(self):
        controller = FleetController()
        manifest, signature, public = signed_manifest()
        gateway = controller.gateways[0]
        status, body = controller.post_manifest(
            {"gateway_id": gateway["id"], "manifest": manifest,
             "signature_hex": signature, "public_key_hex": public}
        )
        self.assertEqual(status, 200)
        self.assertTrue(body["accepted"])

    def test_rollback_via_api_and_conflict(self):
        controller = FleetController()
        status, command = controller.post_rollback(
            {"action": "begin", "gateway_id": "gw-0001",
             "idempotency_key": "api-key"}
        )
        self.assertEqual(status, 200)
        status, body = controller.post_rollback(
            {"command_id": command["command_id"], "to_state": "VERIFIED"}
        )
        self.assertEqual(status, 409)

    def test_custom_fractions(self):
        fleet = generate_fleet()
        plan = plan_waves(fleet, (0.5, 1.0))
        self.assertEqual(len(plan["waves"]), 2)
        self.assertEqual(plan["quotas"][0], math.ceil(0.5 * 278))
        self.assertEqual(sum(len(w) for w in plan["waves"]), 278)

    def test_canonical_manifest_key_order_independent(self):
        manifest, signature, public = signed_manifest()
        reordered = dict(reversed(list(manifest.items())))
        accepted = verify_manifest(reordered, signature, public, "abi-v2")
        self.assertEqual(accepted["bundle_id"], "fw-2.0.0")

    def test_watcher_concurrent_records(self):
        watcher = HealthWatcher()

        def feed(start):
            for i in range(start, start + 25):
                watcher.record(f"gw-{i:04d}", ok=True)

        threads = [threading.Thread(target=feed, args=(n * 25,))
                   for n in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(watcher.stats()["samples"], 100)
        self.assertTrue(watcher.can_promote())

    def test_concurrent_same_key_single_command(self):
        manager = RollbackManager(generate_fleet())
        results = []

        def begin():
            results.append(manager.begin("gw-0010", "shared-key"))

        threads = [threading.Thread(target=begin) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len({r["command_id"] for r in results}), 1)
        self.assertEqual(len(manager.commands()), 1)
