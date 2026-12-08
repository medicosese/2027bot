"""
TAMA v2 — CLEAN SQLITE STATE, EXECUTION TELEMETRY & PARALLEL SHADOW TRACKER
===========================================================================
Stores structured audit records for every 8h rebalance, every GTX/IOC order fill
(with realized slippage in bps), every 15m reconciliation snapshot, risk events,
and a parallel $1,000 full-24-coin paper shadow portfolio.
"""
import os
import json
import sqlite3
import datetime
import threading
from typing import Dict, List, Any, Optional


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


class StateStore:
    def __init__(self, db_path: str):
        self.db_path = db_path
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS kv_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS rebalances (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bar_end_ms INTEGER UNIQUE,
                    ts_utc TEXT NOT NULL,
                    stage TEXT,
                    working_equity REAL,
                    exchange_margin_bal REAL,
                    target_leverage REAL,
                    risk_action TEXT,
                    n_orders INTEGER,
                    n_filled INTEGER,
                    n_rejected INTEGER,
                    maker_notional REAL,
                    taker_notional REAL,
                    avg_slippage_bps REAL,
                    n_long INTEGER,
                    n_short INTEGER,
                    planned_gross REAL,
                    details_json TEXT
                );
                CREATE TABLE IF NOT EXISTS orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts_utc TEXT NOT NULL,
                    bar_end_ms INTEGER,
                    client_order_id TEXT,
                    symbol TEXT,
                    action TEXT,
                    side TEXT,
                    reduce_only INTEGER,
                    requested_qty REAL,
                    filled_qty REAL,
                    maker_qty REAL,
                    taker_qty REAL,
                    notional_usd REAL,
                    avg_price REAL,
                    arrival_mid REAL,
                    slippage_bps REAL,
                    status TEXT,
                    reject_code INTEGER
                );
                CREATE TABLE IF NOT EXISTS reconciliations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts_utc TEXT NOT NULL,
                    healthy INTEGER,
                    wallet_balance REAL,
                    margin_balance REAL,
                    working_equity REAL,
                    pnl_since_start REAL,
                    drawdown_pct REAL,
                    gross_notional REAL,
                    net_notional REAL,
                    effective_leverage REAL,
                    n_positions INTEGER,
                    stray_orders INTEGER,
                    drift_usd REAL,
                    details_json TEXT
                );
                CREATE TABLE IF NOT EXISTS shadow_tracker (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bar_end_ms INTEGER UNIQUE,
                    ts_utc TEXT NOT NULL,
                    shadow_equity REAL,
                    bar_ret_pct REAL,
                    cum_ret_pct REAL,
                    weights_json TEXT,
                    prices_json TEXT
                );
                CREATE TABLE IF NOT EXISTS risk_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts_utc TEXT NOT NULL,
                    level TEXT,
                    event_type TEXT,
                    message TEXT
                );
                """
            )

    def set_meta(self, key: str, value: Any) -> None:
        raw = json.dumps(value) if not isinstance(value, str) else value
        with self._lock, self._conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO kv_meta (key, value, updated_at) VALUES (?, ?, ?)",
                (key, raw, _utc_now()),
            )

    def get_meta(self, key: str, default: Any = None) -> Any:
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT value FROM kv_meta WHERE key = ?", (key,)).fetchone()
            if not row:
                return default
            try:
                return json.loads(row["value"])
            except Exception:
                return row["value"]

    def has_rebalance_bar(self, bar_end_ms: int) -> bool:
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT 1 FROM rebalances WHERE bar_end_ms = ?", (int(bar_end_ms),)).fetchone()
            return row is not None

    def record_rebalance(self, rec: Dict[str, Any]) -> None:
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO rebalances (
                    bar_end_ms, ts_utc, stage, working_equity, exchange_margin_bal,
                    target_leverage, risk_action, n_orders, n_filled, n_rejected,
                    maker_notional, taker_notional, avg_slippage_bps,
                    n_long, n_short, planned_gross, details_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(rec["bar_end_ms"]),
                    _utc_now(),
                    rec.get("stage", ""),
                    float(rec.get("working_equity", 0.0)),
                    float(rec.get("exchange_margin_bal", 0.0)),
                    float(rec.get("target_leverage", 0.0)),
                    rec.get("risk_action", "NORMAL"),
                    int(rec.get("n_orders", 0)),
                    int(rec.get("n_filled", 0)),
                    int(rec.get("n_rejected", 0)),
                    float(rec.get("maker_notional", 0.0)),
                    float(rec.get("taker_notional", 0.0)),
                    float(rec.get("avg_slippage_bps", 0.0)),
                    int(rec.get("n_long", 0)),
                    int(rec.get("n_short", 0)),
                    float(rec.get("planned_gross", 0.0)),
                    json.dumps(rec.get("details", {})),
                ),
            )

    def record_order(self, bar_end_ms: int, cid: str, action: str, res: Dict[str, Any]) -> None:
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT INTO orders (
                    ts_utc, bar_end_ms, client_order_id, symbol, action, side, reduce_only,
                    requested_qty, filled_qty, maker_qty, taker_qty, notional_usd,
                    avg_price, arrival_mid, slippage_bps, status, reject_code
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    _utc_now(),
                    int(bar_end_ms),
                    cid,
                    res.get("symbol", ""),
                    action,
                    res.get("side", ""),
                    1 if res.get("reduce_only") else 0,
                    float(res.get("requested_qty", 0.0)),
                    float(res.get("filled_qty", 0.0)),
                    float(res.get("maker_qty", 0.0)),
                    float(res.get("taker_qty", 0.0)),
                    float(res.get("notional_usd", 0.0)),
                    float(res.get("avg_price", 0.0)),
                    float(res.get("arrival_mid", 0.0)),
                    float(res.get("slippage_bps", 0.0)),
                    res.get("status", ""),
                    res.get("reject_code"),
                ),
            )

    def record_reconciliation(self, recon: Dict[str, Any]) -> None:
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT INTO reconciliations (
                    ts_utc, healthy, wallet_balance, margin_balance, working_equity,
                    pnl_since_start, drawdown_pct, gross_notional, net_notional,
                    effective_leverage, n_positions, stray_orders, drift_usd, details_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    _utc_now(),
                    1 if recon.get("healthy") else 0,
                    float(recon.get("wallet_balance", 0.0)),
                    float(recon.get("margin_balance", 0.0)),
                    float(recon.get("working_equity", 0.0)),
                    float(recon.get("pnl_since_start", 0.0)),
                    float(recon.get("drawdown_pct", 0.0)),
                    float(recon.get("gross_notional", 0.0)),
                    float(recon.get("net_notional", 0.0)),
                    float(recon.get("effective_leverage", 0.0)),
                    int(recon.get("n_positions", 0)),
                    int(recon.get("stray_open_orders", 0)),
                    float(recon.get("position_drift_usd", 0.0)),
                    json.dumps(recon),
                ),
            )

    def update_shadow_tracker(
        self,
        bar_end_ms: int,
        target_weights: Dict[str, float],
        mark_prices: Dict[str, float],
        start_equity: float = 1000.0,
        leverage: float = 5.0,
        fee_bps_side: float = 3.5,
    ) -> Dict[str, float]:
        """Parallel $1,000 full 24-coin paper tracker to compare vs constrained $20 execution."""
        with self._lock, self._conn() as conn:
            prev = conn.execute(
                "SELECT shadow_equity, weights_json, prices_json FROM shadow_tracker ORDER BY bar_end_ms DESC LIMIT 1"
            ).fetchone()
            if prev is None:
                eq = start_equity
                bar_ret = 0.0
            else:
                prev_eq = float(prev["shadow_equity"])
                prev_w = json.loads(prev["weights_json"])
                prev_p = json.loads(prev["prices_json"])
                p_ret = 0.0
                for s, w in prev_w.items():
                    p0 = float(prev_p.get(s, 0.0))
                    p1 = float(mark_prices.get(s, p0))
                    if p0 > 0 and p1 > 0:
                        p_ret += w * leverage * ((p1 - p0) / p0)
                to = sum(abs(target_weights.get(s, 0.0) - prev_w.get(s, 0.0)) for s in set(target_weights) | set(prev_w))
                cost = to * leverage * (fee_bps_side / 10000.0)
                bar_ret = p_ret - cost
                eq = max(0.0, prev_eq * (1.0 + bar_ret))
            cum_ret = (eq / start_equity - 1.0) * 100.0
            conn.execute(
                """
                INSERT OR REPLACE INTO shadow_tracker
                (bar_end_ms, ts_utc, shadow_equity, bar_ret_pct, cum_ret_pct, weights_json, prices_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(bar_end_ms),
                    _utc_now(),
                    eq,
                    bar_ret * 100.0,
                    cum_ret,
                    json.dumps(target_weights),
                    json.dumps({s: mark_prices.get(s, 0.0) for s in target_weights}),
                ),
            )
            return {"shadow_equity": eq, "bar_ret_pct": bar_ret * 100.0, "cum_ret_pct": cum_ret}

    def record_risk_event(self, level: str, event_type: str, message: str) -> None:
        with self._lock, self._conn() as conn:
            conn.execute(
                "INSERT INTO risk_events (ts_utc, level, event_type, message) VALUES (?, ?, ?, ?)",
                (_utc_now(), level, event_type, message),
            )

    def get_dashboard_snapshot(self) -> Dict[str, Any]:
        with self._lock, self._conn() as conn:
            n_reb = conn.execute("SELECT COUNT(*) FROM rebalances").fetchone()[0]
            last_reb = conn.execute("SELECT * FROM rebalances ORDER BY bar_end_ms DESC LIMIT 1").fetchone()
            last_rec = conn.execute("SELECT * FROM reconciliations ORDER BY id DESC LIMIT 1").fetchone()
            last_sh = conn.execute("SELECT * FROM shadow_tracker ORDER BY bar_end_ms DESC LIMIT 1").fetchone()
            ord_agg = conn.execute(
                """
                SELECT COUNT(*) AS cnt,
                       SUM(CASE WHEN status='REJECTED' THEN 1 ELSE 0 END) AS rej,
                       SUM(CASE WHEN reject_code=-4164 THEN 1 ELSE 0 END) AS min_notl_rej,
                       AVG(CASE WHEN filled_qty > 0 THEN slippage_bps END) AS avg_slip,
                       SUM(maker_qty * avg_price) AS maker_usd,
                       SUM(taker_qty * avg_price) AS taker_usd
                FROM orders
                """
            ).fetchone()
            recent_ev = [
                dict(r)
                for r in conn.execute("SELECT ts_utc, level, event_type, message FROM risk_events ORDER BY id DESC LIMIT 10").fetchall()
            ]
        m_usd = float(ord_agg["maker_usd"] or 0.0)
        t_usd = float(ord_agg["taker_usd"] or 0.0)
        tot_usd = m_usd + t_usd
        return {
            "total_rebalances": int(n_reb),
            "last_rebalance": dict(last_reb) if last_reb else None,
            "last_reconciliation": dict(last_rec) if last_rec else None,
            "shadow_1000_tracker": {
                "equity_usd": float(last_sh["shadow_equity"]) if last_sh else 1000.0,
                "cum_ret_pct": float(last_sh["cum_ret_pct"]) if last_sh else 0.0,
                "bar_ret_pct": float(last_sh["bar_ret_pct"]) if last_sh else 0.0,
            },
            "execution_quality": {
                "total_orders": int(ord_agg["cnt"] or 0),
                "rejected_orders": int(ord_agg["rej"] or 0),
                "min_notional_rejections": int(ord_agg["min_notl_rej"] or 0),
                "avg_realized_slippage_bps": round(float(ord_agg["avg_slip"] or 0.0), 2),
                "maker_fill_share_pct": round((m_usd / tot_usd * 100.0) if tot_usd > 0 else 0.0, 1),
                "total_volume_usd": round(tot_usd, 2),
            },
            "recent_risk_events": recent_ev,
        }
