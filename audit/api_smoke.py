#!/usr/bin/env python3
"""FastAPI TestClient smoke run plus PostgreSQL schema parse.

Requires fastapi, httpx, and pglast in the active venv; writes
 audit/api_smoke.json with measured status codes.
"""
import hashlib, json, sys, tempfile, shutil, subprocess
from pathlib import Path
ROOT = Path.home()/"workspace/clawhunt-16914/iiot-ota-fleet-evolve-16914"
tmp = Path(tempfile.mkdtemp())
shutil.copytree(ROOT, tmp/"repo", ignore=shutil.ignore_patterns(".git","__pycache__",".ruff_cache","audit"))
subprocess.run(["git","init","-q"],cwd=tmp/"repo",check=True)
subprocess.run(["git","apply","solution/reference.patch"],cwd=tmp/"repo",check=True)
sys.path.insert(0, str(tmp/"repo"/"environment"))
from fastapi.testclient import TestClient
from app.api import create_app, FleetController
from app.manifest_guard import canonical_manifest_bytes, ed25519_public_key, ed25519_sign
ctl = FleetController()
client = TestClient(create_app(ctl))
out = {}
r = client.get("/api/v1/gateways"); out["get_gateways"] = [r.status_code, r.json()["count"]]
r = client.post("/api/v1/plan"); out["post_plan_quotas"] = [r.status_code, r.json()["quotas"]]
manifest = {"bundle_id":"fw-2.0.0","version":"2.0.0","hardware_abi":["abi-v2"],
            "payload_sha256": hashlib.sha256(b"img").hexdigest()}
seed = bytes(range(32))
sig = ed25519_sign(seed, canonical_manifest_bytes(manifest)).hex()
pub = ed25519_public_key(seed).hex()
abi3 = next(g for g in ctl.gateways if g["hardware_abi"]=="abi-v3")
r = client.post("/api/v1/manifests", json={"gateway_id":abi3["id"],"manifest":manifest,
                "signature_hex":sig,"public_key_hex":pub})
out["post_manifest_abi_mismatch"] = [r.status_code, r.json()["error"]]
for i in range(20):
    r = client.post("/api/v1/heartbeats", json={"gateway_id":f"gw-{i+1:04d}","ok":i>=2})
out["post_heartbeats_can_promote"] = [r.status_code, r.json()["can_promote"]]
r = client.post("/api/v1/rollback", json={"action":"begin","gateway_id":"gw-0001","idempotency_key":"smoke"})
cmd = r.json()["command_id"]; out["rollback_begin"] = [r.status_code, r.json()["state"]]
r = client.post("/api/v1/rollback", json={"command_id":cmd,"to_state":"VERIFIED"})
out["rollback_illegal_transition"] = [r.status_code]
import pglast
stmts = pglast.parse_sql((ROOT/"environment/db/schema.sql").read_text())
out["schema_sql_statements_parsed"] = len(stmts)
(ROOT/"audit/api_smoke.json").write_text(json.dumps(out, indent=2)+"\n")
print(json.dumps(out))
