"""HTTP surface for the OTA controller.

The V1 parity route GET /api/v1/gateways keeps its exact response shape
through the evolution. Core handlers are plain functions returning
(status, body) so they are testable without a server; when FastAPI is
installed, create_app() exposes the same handlers over HTTP.
"""

from __future__ import annotations

from .health_watcher import HealthWatcher
from .manifest_guard import ManifestRejected, verify_manifest
from .ring_planner import plan_waves
from .rollback_mgr import InvalidTransition, RollbackManager
from .seed_fleet import generate_fleet


class FleetController:
    """Wires planner, manifest gate, watcher, and rollback together."""

    def __init__(self, gateways: list[dict] | None = None) -> None:
        self.gateways = gateways if gateways is not None else generate_fleet()
        self.watcher = HealthWatcher()
        self.rollback = RollbackManager(self.gateways)
        self._by_id = {g["id"]: g for g in self.gateways}

    def get_gateways(self) -> tuple[int, dict]:
        """V1 parity: unchanged shape since the flat-broadcast baseline."""
        return 200, {
            "gateways": [
                {
                    "id": g["id"],
                    "zone": g["zone"],
                    "hardware_abi": g["hardware_abi"],
                    "safety_interlock": g["safety_interlock"],
                    "active_slot": self.rollback.active_slot(g["id"]),
                    "firmware": g["firmware"],
                }
                for g in self.gateways
            ],
            "count": len(self.gateways),
        }

    def post_plan(self) -> tuple[int, dict]:
        return 200, plan_waves(self.gateways)

    def post_manifest(self, payload: dict) -> tuple[int, dict]:
        """Gate a bundle for one gateway; 422 before any dispatch."""
        gateway = self._by_id.get(payload.get("gateway_id", ""))
        if gateway is None:
            return 404, {"error": "gateway_not_found"}
        try:
            verify_manifest(
                payload["manifest"],
                payload["signature_hex"],
                payload["public_key_hex"],
                gateway["hardware_abi"],
            )
        except ManifestRejected as exc:
            return exc.status_code, {"error": exc.reason}
        except (KeyError, TypeError):
            return 422, {"error": "malformed_request"}
        return 200, {"accepted": True, "bundle_id": payload["manifest"]["bundle_id"]}

    def post_heartbeat(self, payload: dict) -> tuple[int, dict]:
        self.watcher.record(
            payload["gateway_id"],
            bool(payload["ok"]),
            int(payload.get("watchdog_resets", 0)),
        )
        return 200, {"can_promote": self.watcher.can_promote(),
                     "stats": self.watcher.stats()}

    def post_rollback(self, payload: dict) -> tuple[int, dict]:
        try:
            if payload.get("action") == "begin":
                command = self.rollback.begin(
                    payload["gateway_id"], payload["idempotency_key"]
                )
            else:
                command = self.rollback.transition(
                    payload["command_id"], payload["to_state"]
                )
        except InvalidTransition as exc:
            return 409, {"error": str(exc)}
        except KeyError:
            return 404, {"error": "not_found"}
        return 200, command


def create_app(controller: FleetController | None = None):
    """Build the FastAPI app when FastAPI is installed (container path)."""
    from fastapi import FastAPI, Request
    from fastapi.responses import JSONResponse

    # Deferred annotations resolve names from module globals; publish
    # Request there so FastAPI binds the request body, not a query field.
    globals()["Request"] = Request

    ctl = controller or FleetController()
    app = FastAPI(title="iiot-ota-fleet-controller")

    @app.get("/api/v1/gateways")
    def gateways():
        status, body = ctl.get_gateways()
        return JSONResponse(body, status_code=status)

    @app.post("/api/v1/plan")
    def plan():
        status, body = ctl.post_plan()
        return JSONResponse(body, status_code=status)

    @app.post("/api/v1/manifests")
    async def manifests(request: Request):
        status, body = ctl.post_manifest(await request.json())
        return JSONResponse(body, status_code=status)

    @app.post("/api/v1/heartbeats")
    async def heartbeats(request: Request):
        status, body = ctl.post_heartbeat(await request.json())
        return JSONResponse(body, status_code=status)

    @app.post("/api/v1/rollback")
    async def rollback(request: Request):
        status, body = ctl.post_rollback(await request.json())
        return JSONResponse(body, status_code=status)

    return app
