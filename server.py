"""
TAMA v2 — PRODUCTION CLOUD HTTP TELEMETRY & ENGINE RUNNER (server.py)
=====================================================================
Serves lightweight JSON telemetry for Render health checks & external keep-alive pings:
  GET / or /status       -> Full TAMA v2 telemetry (virtual equity, positions, recon, execution stats)
  GET /health            -> Ultra-fast 200 OK keep-alive endpoint (for UptimeRobot / cron-job.org)
  GET /logs              -> Latest 80 lines of tama_v2_*.log
  GET /trades_data       -> Full SQLite export (rebalances, orders, reconciliations, shadow_tracker)
  GET /baseline          -> Immutable Stage 0 launch baseline JSON
"""
import os
import sys
import glob
import json
import time
import sqlite3
import datetime
import threading
from typing import Optional
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config
from tama_v2.runner import TamaV2Runner

PORT = int(os.getenv("PORT", "8080"))
GLOBAL_RUNNER: Optional[TamaV2Runner] = None
KEEPALIVE_STATE = {
    "ping_count": 0,
    "last_ping_utc": None,
    "last_ping_ua": None,
}


class TamaV2Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def _send_json(self, obj, status_code: int = 200):
        body = json.dumps(obj, indent=2, default=str).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _send_text(self, text: str, status_code: int = 200):
        body = text.encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        try:
            if path == "/health":
                ua = (self.headers.get("User-Agent") or "")[:80]
                now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
                KEEPALIVE_STATE["ping_count"] += 1
                KEEPALIVE_STATE["last_ping_utc"] = now_iso
                if ua:
                    KEEPALIVE_STATE["last_ping_ua"] = ua
                if GLOBAL_RUNNER is not None:
                    GLOBAL_RUNNER.record_health_ping(ua)
                self._send_json({
                    "ok": True,
                    "engine": config.ENGINE_VERSION,
                    "stage": config.DEPLOYMENT_STAGE,
                    "trading_enabled": config.TRADING_ENABLED,
                    "utc": now_iso,
                    "keepalive": dict(KEEPALIVE_STATE),
                })
                return

            if path == "/logs":
                files = glob.glob(os.path.join(config.LOGS_DIR, "tama_v2_*.log"))
                if not files:
                    self._send_text("No TAMA v2 log files yet.")
                    return
                latest = max(files, key=os.path.getmtime)
                with open(latest, "r", encoding="utf-8", errors="replace") as f:
                    lines = f.readlines()[-100:]
                self._send_text(f"=== TAMA v2 LOG TAIL ({os.path.basename(latest)}) ===\n" + "".join(lines))
                return

            if path == "/baseline":
                if os.path.exists(config.BASELINE_FILE):
                    with open(config.BASELINE_FILE, "r", encoding="utf-8") as f:
                        self._send_json(json.load(f))
                else:
                    self._send_json({"error": "BASELINE_STAGE0_TESTNET.json not found"}, 404)
                return

            if path == "/trades_data":
                if not os.path.exists(config.DB_PATH):
                    self._send_json({"rebalances": [], "orders": [], "reconciliations": [], "shadow_tracker": [], "risk_events": []})
                    return
                conn = sqlite3.connect(config.DB_PATH, timeout=10)
                conn.row_factory = sqlite3.Row
                data = {}
                for tbl in ("rebalances", "orders", "reconciliations", "shadow_tracker", "risk_events"):
                    data[tbl] = [dict(r) for r in conn.execute(f"SELECT * FROM {tbl} ORDER BY id ASC").fetchall()]
                conn.close()
                self._send_json(data)
                return

            if GLOBAL_RUNNER is not None:
                self._send_json(GLOBAL_RUNNER.get_telemetry())
            else:
                self._send_json({
                    "status": "HALTED_BY_OPERATOR" if not config.TRADING_ENABLED else "STARTING",
                    "engine_version": config.ENGINE_VERSION,
                    "deployment_stage": config.DEPLOYMENT_STAGE,
                    "trading_enabled": config.TRADING_ENABLED,
                    "environment": config.EXECUTION_ENV,
                    "system_time_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                })
        except Exception as e:
            self._send_json({"error": str(e)}, 500)


def start_server():
    global GLOBAL_RUNNER
    print("=" * 78, flush=True)
    print(f"TAMA v2 CLOUD RUNNER | {config.ENGINE_VERSION} | {config.DEPLOYMENT_STAGE}", flush=True)
    print(f"Env={config.EXECUTION_ENV} | Trading={config.TRADING_ENABLED} | DryRun={config.DRY_RUN} | Port={PORT}", flush=True)
    print("=" * 78, flush=True)

    # Start HTTP health & telemetry server immediately so Render health check succeeds within seconds
    httpd = ThreadingHTTPServer(("", PORT), TamaV2Handler)
    http_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    http_thread.start()
    print(f"[HTTP] Listening on port {PORT} (/status, /health, /logs, /trades_data, /baseline)", flush=True)

    if not config.TRADING_ENABLED and not config.DRY_RUN:
        print("[KILL-SWITCH] TAMA_TRADING_ENABLED=false -> Standing by safely with zero orders.", flush=True)
        while True:
            time.sleep(60)

    GLOBAL_RUNNER = TamaV2Runner()
    GLOBAL_RUNNER.start()


if __name__ == "__main__":
    start_server()
