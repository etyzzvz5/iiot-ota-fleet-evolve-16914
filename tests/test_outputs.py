"""Behavioural grading tests for the IIoT OTA evolution.

Imports only the public module interfaces declared in instruction.md,
so any correct implementation passes regardless of internal design.
"""

import hashlib
import math
import threading
import unittest

from environment.app.api import FleetController
from environment.app.health_watcher import HealthWatcher
from environment.app.manifest_guard import (
    ManifestRejected,
    canonical_manifest_bytes,
    ed25519_public_key,
    ed25519_sign,
    ed25519_verify,
    verify_manifest,
)
from environment.app.ring_planner import plan_waves
from environment.app.rollback_mgr import InvalidTransition, RollbackManager
from environment.app.seed_fleet import fleet_digest, generate_fleet

SEED_BYTES = bytes(range(32))


def signed_manifest(abi=("abi-v2", "abi-v3"), bundle_id="fw-2.0.0"):
    manifest = {
        "bundle_id": bundle_id,
        "version": "2.0.0",
        "hardware_abi": list(abi),
        "payload_sha256": hashlib.sha256(b"firmware-image").hexdigest(),
    }
    signature = ed25519_sign(SEED_BYTES, canonical_manifest_bytes(manifest))
    public = ed25519_public_key(SEED_BYTES)
    return manifest, signature.hex(), public.hex()


def sign_payload(payload, seed=SEED_BYTES):
    return ed25519_sign(seed, canonical_manifest_bytes(payload)).hex()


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
        self.assertEqual(expected, [14, 70, 278])
        cumulative = 0
        for wave, quota in zip(self.plan["waves"], expected):
            cumulative += len(wave)
            self.assertEqual(cumulative, quota)

    def test_interlock_never_scheduled(self):
        interlocked = {g["id"] for g in self.fleet if g["safety_interlock"]}
        scheduled = {gid for wave in self.plan["waves"] for gid in wave}
        self.assertTrue(interlocked.isdisjoint(scheduled))
        self.assertEqual(set(self.plan["deferred"]), interlocked)
        self.assertEqual(len(self.plan["deferred"]), 42)

    def test_waves_disjoint_and_complete(self):
        scheduled = [gid for wave in self.plan["waves"] for gid in wave]
        self.assertEqual(len(scheduled), len(set(scheduled)))
        eligible = {g["id"] for g in self.fleet if not g["safety_interlock"]}
        self.assertEqual(set(scheduled), eligible)
        self.assertEqual(self.plan["eligible_total"], 278)

    def test_deterministic_under_shuffle(self):
        self.assertEqual(plan_waves(self.fleet), self.plan)
        shuffled = list(reversed(self.fleet))
        again = plan_waves(shuffled)
        self.assertEqual(
            [sorted(w) for w in again["waves"]],
            [sorted(w) for w in self.plan["waves"]],
        )
        self.assertEqual(set(again["deferred"]), set(self.plan["deferred"]))

    def test_invalid_fractions_rejected(self):
        bad_sets = [
            (),
            (0.5, 0.25, 1.0),
            (0.05, 0.25),
            (0.0, 1.0),
            (1.5,),
            (0.25, 0.25, 1.0),
            (-0.1, 1.0),
            (float("nan"), 1.0),
            ("0.5", 1.0),
        ]
        for bad in bad_sets:
            with self.assertRaises(ValueError, msg=repr(bad)):
                plan_waves(self.fleet, bad)

    def test_custom_fractions(self):
        plan = plan_waves(self.fleet, (0.5, 1.0))
        self.assertEqual(len(plan["waves"]), 2)
        self.assertEqual(plan["quotas"][0], math.ceil(0.5 * 278))
        self.assertEqual(sum(len(w) for w in plan["waves"]), 278)

    def test_empty_and_single_gateway_fleets(self):
        empty = plan_waves([])
        self.assertEqual(empty["waves"], [[], [], []])
        self.assertEqual(empty["quotas"], [0, 0, 0])
        self.assertEqual(empty["eligible_total"], 0)
        single = [dict(self.fleet[0], safety_interlock=False)]
        plan = plan_waves(single)
        self.assertEqual(plan["quotas"], [1, 1, 1])
        self.assertEqual([len(w) for w in plan["waves"]], [1, 0, 0])

    def test_unseen_fleet_shape(self):
        fleet = [
            {"id": "node-%03d" % i, "zone": "z%d" % (i % 3),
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
        self.assertFalse(ed25519_verify(public, b"", signature[:-1] + b"\x00"))

    def test_canonical_bytes_exact(self):
        manifest = {"b": 1, "a": [2, 3]}
        self.assertEqual(canonical_manifest_bytes(manifest), b'{"a":[2,3],"b":1}')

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
        self.assertEqual(ctx.exception.reason, "signature_invalid")

    def test_signature_from_other_key_rejected(self):
        manifest, _signature, public = signed_manifest()
        other = sign_payload(manifest, seed=bytes(range(32, 64)))
        with self.assertRaises(ManifestRejected) as ctx:
            verify_manifest(manifest, other, public, "abi-v2")
        self.assertEqual(ctx.exception.reason, "signature_invalid")

    def test_abi_mismatch_rejected_422(self):
        manifest, signature, public = signed_manifest(abi=("abi-v2",))
        with self.assertRaises(ManifestRejected) as ctx:
            verify_manifest(manifest, signature, public, "abi-v3")
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(ctx.exception.reason, "abi_mismatch")

    def test_structural_reasons(self):
        manifest, _signature, public = signed_manifest()
        cases = []
        bad_digest = dict(manifest, payload_sha256="not-a-digest")
        cases.append((bad_digest, "payload_digest_malformed"))
        short_digest = dict(manifest, payload_sha256="ab" * 16)
        cases.append((short_digest, "payload_digest_malformed"))
        empty_abi = dict(manifest, hardware_abi=[])
        cases.append((empty_abi, "abi_matrix_empty"))
        for field in ("bundle_id", "version", "hardware_abi", "payload_sha256"):
            incomplete = {k: v for k, v in manifest.items() if k != field}
            cases.append((incomplete, "missing_field:" + field))
        for payload, reason in cases:
            with self.assertRaises(ManifestRejected, msg=reason) as ctx:
                verify_manifest(payload, sign_payload(payload), public, "abi-v2")
            self.assertEqual(ctx.exception.reason, reason)

    def test_signature_encoding_rejected(self):
        manifest, signature, public = signed_manifest()
        for bad_signature, bad_public in [
            ("zz" + signature[2:], public),
            (signature[:64], public),
            (signature, public[:32]),
            (signature, "not-hex"),
        ]:
            with self.assertRaises(ManifestRejected) as ctx:
                verify_manifest(manifest, bad_signature, bad_public, "abi-v2")
            self.assertEqual(ctx.exception.reason, "signature_encoding")

    def test_canonical_key_order_independent(self):
        manifest, signature, public = signed_manifest()
        reordered = dict(reversed(list(manifest.items())))
        accepted = verify_manifest(reordered, signature, public, "abi-v2")
        self.assertEqual(accepted["bundle_id"], "fw-2.0.0")


class WatcherTests(unittest.TestCase):
    def test_healthy_ring_promotes(self):
        watcher = HealthWatcher()
        for i in range(20):
            watcher.record("gw-%04d" % i, ok=True)
        self.assertTrue(watcher.can_promote())
        self.assertFalse(watcher.halted)
        self.assertIsNone(watcher.halt_reason)

    def test_failure_rate_over_4pct_halts_and_latches(self):
        watcher = HealthWatcher()
        for i in range(20):
            watcher.record("gw-%04d" % i, ok=(i >= 2))
        self.assertTrue(watcher.halted)
        self.assertEqual(watcher.halt_reason, "failure_rate")
        self.assertFalse(watcher.can_promote())
        for i in range(100):
            watcher.record("gw-%04d" % (100 + i), ok=True)
        self.assertTrue(watcher.halted)
        watcher.reset()
        self.assertTrue(watcher.can_promote())
        self.assertEqual(watcher.stats()["samples"], 0)

    def test_exactly_4pct_does_not_halt(self):
        watcher = HealthWatcher()
        for i in range(25):
            watcher.record("gw-%04d" % i, ok=(i < 24))
        self.assertFalse(watcher.halted)
        self.assertAlmostEqual(watcher.stats()["failure_rate"], 0.04)

    def test_small_sample_does_not_halt(self):
        watcher = HealthWatcher()
        watcher.record("gw-0001", ok=False)
        watcher.record("gw-0002", ok=False)
        self.assertFalse(watcher.halted)
        self.assertEqual(watcher.stats()["samples"], 2)

    def test_watchdog_spike_halts_at_limit(self):
        watcher = HealthWatcher()
        for i in range(5):
            watcher.record("gw-%04d" % i, ok=True, watchdog_resets=2)
        self.assertTrue(watcher.halted)
        self.assertEqual(watcher.halt_reason, "watchdog_spike")
        self.assertEqual(watcher.stats()["watchdog_resets"], 10)

    def test_stats_shape(self):
        watcher = HealthWatcher()
        watcher.record_batch([("gw-0001", True, 1), ("gw-0002", False, 2)])
        stats = watcher.stats()
        self.assertEqual(
            set(stats),
            {"samples", "failures", "failure_rate", "watchdog_resets",
             "halted", "halt_reason"},
        )
        self.assertEqual(stats["failures"], 1)
        self.assertEqual(watcher.per_gateway()["gw-0002"]["failures"], 1)
        self.assertEqual(len(watcher.recent(1)), 1)

    def test_concurrent_records(self):
        watcher = HealthWatcher()

        def feed(start):
            for i in range(start, start + 25):
                watcher.record("gw-%04d" % i, ok=True)

        threads = [threading.Thread(target=feed, args=(n * 25,)) for n in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(watcher.stats()["samples"], 100)
        self.assertTrue(watcher.can_promote())


class RollbackTests(unittest.TestCase):
    def setUp(self):
        self.fleet = generate_fleet()
        self.manager = RollbackManager(self.fleet)

    def test_verified_flips_slot(self):
        gateway = self.fleet[0]
        origin = self.manager.active_slot(gateway["id"])
        command = self.manager.begin(gateway["id"], "key-1")
        self.assertEqual(command["state"], "PENDING")
        self.assertEqual(command["origin_slot"], origin)
        self.manager.transition(command["command_id"], "FLASHING")
        done = self.manager.transition(command["command_id"], "VERIFIED")
        self.assertEqual(done["state"], "VERIFIED")
        self.assertEqual(
            self.manager.active_slot(gateway["id"]), command["target_slot"]
        )
        self.assertNotEqual(self.manager.active_slot(gateway["id"]), origin)

    def test_rollback_restores_slot(self):
        gateway = self.fleet[1]
        origin = self.manager.active_slot(gateway["id"])
        command = self.manager.begin(gateway["id"], "key-2")
        self.manager.transition(command["command_id"], "FLASHING")
        self.manager.transition(command["command_id"], "ROLLED_BACK")
        self.assertEqual(self.manager.active_slot(gateway["id"]), origin)

    def test_illegal_transitions_rejected(self):
        command = self.manager.begin(self.fleet[2]["id"], "key-3")
        for target in ("VERIFIED", "ROLLED_BACK", "PENDING", "BOGUS"):
            with self.assertRaises(InvalidTransition, msg=target):
                self.manager.transition(command["command_id"], target)
        self.manager.transition(command["command_id"], "FLASHING")
        with self.assertRaises(InvalidTransition):
            self.manager.transition(command["command_id"], "PENDING")
        self.manager.transition(command["command_id"], "VERIFIED")
        for target in ("FLASHING", "ROLLED_BACK", "VERIFIED"):
            with self.assertRaises(InvalidTransition, msg=target):
                self.manager.transition(command["command_id"], target)

    def test_rollback_restores_origin_after_interleaved_flip(self):
        gateway = self.fleet[5]
        origin = self.manager.active_slot(gateway["id"])
        first = self.manager.begin(gateway["id"], "interleave-1")
        second = self.manager.begin(gateway["id"], "interleave-2")
        self.manager.transition(second["command_id"], "FLASHING")
        self.manager.transition(second["command_id"], "VERIFIED")
        self.assertNotEqual(self.manager.active_slot(gateway["id"]), origin)
        self.manager.transition(first["command_id"], "FLASHING")
        self.manager.transition(first["command_id"], "ROLLED_BACK")
        self.assertEqual(self.manager.active_slot(gateway["id"]), origin)

    def test_terminal_rolled_back_is_final(self):
        command = self.manager.begin("gw-0001", "key-y")
        self.manager.transition(command["command_id"], "FLASHING")
        self.manager.transition(command["command_id"], "ROLLED_BACK")
        with self.assertRaises(InvalidTransition):
            self.manager.transition(command["command_id"], "VERIFIED")

    def test_begin_idempotent_per_key(self):
        first = self.manager.begin(self.fleet[3]["id"], "same-key")
        second = self.manager.begin(self.fleet[3]["id"], "same-key")
        self.assertEqual(first["command_id"], second["command_id"])
        self.assertEqual(len(self.manager.commands()), 1)
        other = self.manager.begin(self.fleet[4]["id"], "same-key")
        self.assertNotEqual(other["command_id"], first["command_id"])

    def test_unknown_gateway_rejected(self):
        with self.assertRaises(KeyError):
            self.manager.begin("gw-9999", "key-x")

    def test_16_concurrent_updates_consistent(self):
        targets = self.fleet[:16]
        errors = []

        def worker(gateway):
            try:
                command = self.manager.begin(gateway["id"], "key-" + gateway["id"])
                self.manager.transition(command["command_id"], "FLASHING")
                self.manager.transition(command["command_id"], "VERIFIED")
            except Exception as exc:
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

    def test_concurrent_same_key_single_command(self):
        results = []

        def begin():
            results.append(self.manager.begin("gw-0010", "shared-key"))

        threads = [threading.Thread(target=begin) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len({r["command_id"] for r in results}), 1)
        self.assertEqual(len(self.manager.commands()), 1)


class ApiTests(unittest.TestCase):
    def test_v1_gateways_shape(self):
        status, body = FleetController(env={}).get_gateways()
        self.assertEqual(status, 200)
        self.assertEqual(body["count"], 320)
        self.assertEqual(
            set(body["gateways"][0]),
            {"id", "zone", "hardware_abi", "safety_interlock",
             "active_slot", "firmware"},
        )

    def test_plan_endpoint_matches_planner(self):
        status, body = FleetController(env={}).post_plan()
        self.assertEqual(status, 200)
        self.assertEqual(body["quotas"], [14, 70, 278])
        self.assertEqual([len(w) for w in body["waves"]], [14, 56, 208])
        self.assertEqual(len(body["deferred"]), 42)

    def test_manifest_endpoint_422_before_dispatch(self):
        controller = FleetController(env={})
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

    def test_manifest_accept_path_via_api(self):
        controller = FleetController(env={})
        manifest, signature, public = signed_manifest()
        gateway = controller.gateways[0]
        status, body = controller.post_manifest(
            {"gateway_id": gateway["id"], "manifest": manifest,
             "signature_hex": signature, "public_key_hex": public}
        )
        self.assertEqual(status, 200)
        self.assertTrue(body["accepted"])

    def test_heartbeat_halt_blocks_promotion_via_api(self):
        controller = FleetController(env={})
        body = {}
        for i in range(20):
            status, body = controller.post_heartbeat(
                {"gateway_id": "gw-%04d" % (i + 1), "ok": i >= 2}
            )
            self.assertEqual(status, 200)
        self.assertFalse(body["can_promote"])
        self.assertEqual(body["stats"]["halt_reason"], "failure_rate")

    def test_rollback_via_api_and_conflict(self):
        controller = FleetController(env={})
        status, command = controller.post_rollback(
            {"action": "begin", "gateway_id": "gw-0001",
             "idempotency_key": "api-key"}
        )
        self.assertEqual(status, 200)
        status, _body = controller.post_rollback(
            {"command_id": command["command_id"], "to_state": "VERIFIED"}
        )
        self.assertEqual(status, 409)

    def test_seed_reproducible(self):
        self.assertEqual(
            fleet_digest(generate_fleet()), fleet_digest(generate_fleet())
        )
        self.assertEqual(len(generate_fleet()), 320)
        self.assertEqual(len({g["zone"] for g in generate_fleet()}), 8)


if __name__ == "__main__":
    unittest.main()
