#!/usr/bin/env python3
"""FastAPI TestClient smoke run plus PostgreSQL schema parse.

Requires fastapi, httpx, and sqlglot in the active venv (audit-only
tools, not runtime dependencies). Writes audit/api_smoke.json with
measured status codes from the solved tree.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent


def solved_tree(dst: Path) -> Path:
    repo = dst / "repo"
    shutil.copytree(
        ROOT, repo,
        ignore=shutil.ignore_patterns(
            ".git", "__pycache__", ".ruff_cache", "audit"
        ),
    )
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(
        ["git", "apply", "solution/reference.patch"], cwd=repo, check=True
    )
    return repo


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        repo = solved_tree(Path(tmp))
        sys.path.insert(0, str(repo / "environment"))
        from fastapi.testclient import TestClient  # noqa: E402
        import sqlglot  # noqa: E402

        from app.api import FleetController, create_app  # noqa: E402
        from app.manifest_guard import (  # noqa: E402
            canonical_manifest_bytes,
            ed25519_public_key,
            ed25519_sign,
        )

        controller = FleetController()
        client = TestClient(create_app(controller))
        out = {}
        resp = client.get("/api/v1/gateways")
        out["get_gateways"] = [resp.status_code, resp.json()["count"]]
        resp = client.post("/api/v1/plan")
        out["post_plan_quotas"] = [resp.status_code, resp.json()["quotas"]]
        manifest = {
            "bundle_id": "fw-2.0.0",
            "version": "2.0.0",
            "hardware_abi": ["abi-v2"],
            "payload_sha256": hashlib.sha256(b"img").hexdigest(),
        }
        seed = bytes(range(32))
        signature = ed25519_sign(
            seed, canonical_manifest_bytes(manifest)
        ).hex()
        public = ed25519_public_key(seed).hex()
        abi_v3 = next(
            g for g in controller.gateways if g["hardware_abi"] == "abi-v3"
        )
        resp = client.post(
            "/api/v1/manifests",
            json={"gateway_id": abi_v3["id"], "manifest": manifest,
                  "signature_hex": signature, "public_key_hex": public},
        )
        out["post_manifest_abi_mismatch"] = [
            resp.status_code, resp.json()["error"]
        ]
        for i in range(20):
            resp = client.post(
                "/api/v1/heartbeats",
                json={"gateway_id": f"gw-{i + 1:04d}", "ok": i >= 2},
            )
        out["post_heartbeats_can_promote"] = [
            resp.status_code, resp.json()["can_promote"]
        ]
        resp = client.post(
            "/api/v1/rollback",
            json={"action": "begin", "gateway_id": "gw-0001",
                  "idempotency_key": "smoke"},
        )
        command_id = resp.json()["command_id"]
        out["rollback_begin"] = [resp.status_code, resp.json()["state"]]
        resp = client.post(
            "/api/v1/rollback",
            json={"command_id": command_id, "to_state": "VERIFIED"},
        )
        out["rollback_illegal_transition"] = [resp.status_code]
        statements = sqlglot.parse(
            (ROOT / "environment/db/schema.sql").read_text(),
            read="postgres",
        )
        out["schema_sql_statements_parsed"] = len(statements)
    (ROOT / "audit/api_smoke.json").write_text(
        json.dumps(out, indent=2) + "\n"
    )
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
