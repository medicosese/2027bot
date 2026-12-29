"""
TAMA v2 — 24/7 PRODUCTION ORCHESTRATOR (8h FUNDING-ALIGNED + 15m RECONCILIATION)
================================================================================
Stateless-safe across ephemeral cloud restarts (Render Free):
  - Checks Binance account & recent orders BEFORE executing so a restart mid-window
    NEVER double-trades or pyramids!
  - Rebalances at every completed 8h UTC boundary (00:00:20, 08:00:20, 16:00:20 UTC).
  - On first fresh launch with 0 positions, executes immediately on the latest completed
    8h boundary so Stage 0 Testnet starts live verification right away.
  - Runs 15-minute exchange reconciliation & circuit-breaker checks continuously.
"""
import os
import time
import logging
import datetime
import threading
from typing import Dict, Any, Optional

import config
from .exchange import BinanceFuturesExchange
from .data_feed import build_enriched_8h_tensor
from .alpha_engine import compute_b_allweather_weights
from .allocator import compute_discrete_targets_and_orders
from .risk_guard import RiskGuard
from .state_store import StateStore

logger = logging.getLogger("TAMA_V2.RUNNER")


def setup_logging() -> None:
    os.makedirs(config.LOGS_DIR, exist_ok=True)
    log_file = os.path.join(
        config.LOGS_DIR,
        f"tama_v2_{datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%d')}.log",
    )
    fmt = logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)-16s | %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if not root.handlers:
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        fh = logging.FileHandler(log_file, encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(sh)
        root.addHandler(fh)


class TamaV2Runner:
    BACKOFF_SCHEDULE_SEC = (60.0, 180.0, 600.0, 1800.0)

    def __init__(self):
        setup_logging()
        self.running = False
        self._started_mono = time.time()
        self.started_at_utc = datetime.datetime.now(datetime.timezone.utc).isoformat()
        self._lock = threading.Lock()

        self.store = StateStore(config.DB_PATH)
        self.exchange = BinanceFuturesExchange(
            api_key=config.ACTIVE_API_KEY,
            api_secret=config.ACTIVE_API_SECRET,
            use_testnet=config.USE_TESTNET,
        )
        self.risk = RiskGuard(
            virtual_equity_start=config.VIRTUAL_EQUITY_START,
            testnet_baseline_wallet=config.TESTNET_BASELINE_WALLET,
            use_testnet=config.USE_TESTNET,
            target_gross_leverage=config.TARGET_GROSS_LEVERAGE,
            hard_min_equity_usd=config.HARD_MIN_EQUITY_USD,
            margin_delever_pct=config.MARGIN_RATIO_DELEVER_PCT,
            margin_flatten_pct=config.MARGIN_RATIO_FLATTEN_PCT,
            dd_throttle_pct=config.DD_THROTTLE_PCT,
            dd_halt_pct=config.DD_HALT_PCT,
            vol_target_enabled=config.VOL_TARGET_ENABLED,
            vol_target_ann=config.VOL_TARGET_ANN,
            vol_min_lev=config.VOL_TARGET_MIN_LEV,
            vol_max_lev=config.VOL_TARGET_MAX_LEV,
        )

        # Restore persisted peak equity if available
        saved_peak = self.store.get_meta("peak_equity")
        if isinstance(saved_peak, (int, float)) and saved_peak > self.risk.peak_equity:
            self.risk.peak_equity = float(saved_peak)

        self.last_bar_end_ms: int = int(self.store.get_meta("last_bar_end_ms", 0) or 0)
        self.expected_targets: Optional[Dict[str, float]] = self.store.get_meta("expected_targets")
        self.last_account: Dict[str, Any] = {}
        self.last_recon: Dict[str, Any] = {}
        self.last_alpha_diag: Dict[str, Any] = {}
        self.last_risk_status: Dict[str, Any] = {}
        self.last_cycle_error: Optional[str] = None
        self.next_rebalance_utc: str = ""
        self._failed_bar_end_ms: int = 0
        self._bar_retry_count: int = 0
        self._next_retry_at: float = 0.0
        self.keepalive_stats: Dict[str, Any] = {
            "ping_count": 0,
            "last_ping_utc": None,
            "last_ping_ua": None,
        }

    def record_health_ping(self, user_agent: str = "") -> None:
        self.keepalive_stats["ping_count"] = int(self.keepalive_stats.get("ping_count", 0)) + 1
        self.keepalive_stats["last_ping_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        if user_agent:
            self.keepalive_stats["last_ping_ua"] = user_agent[:80]

    def _compute_backoff_delay(self, bar_end_ms: int, now_sec: Optional[float] = None) -> float:
        now_t = time.time() if now_sec is None else float(now_sec)
        if bar_end_ms != self._failed_bar_end_ms:
            self._failed_bar_end_ms = int(bar_end_ms)
            self._bar_retry_count = 1
        else:
            self._bar_retry_count += 1
        idx = min(self._bar_retry_count - 1, len(self.BACKOFF_SCHEDULE_SEC) - 1)
        delay = float(self.BACKOFF_SCHEDULE_SEC[idx])
        self._next_retry_at = now_t + delay
        return delay

    def _reset_retry_state(self) -> None:
        self._failed_bar_end_ms = 0
        self._bar_retry_count = 0
        self._next_retry_at = 0.0

    def _bar_already_executed_on_exchange(self, bar_end_ms: int, account: Dict[str, Any]) -> bool:
        """
        Stateless anti-duplication guard across ephemeral Render disk wipes:
        Checks local SQLite, Binance's 1-call COMMISSION income log since bar_end_ms
        (catching closed & newly opened coins alike), AND recent orders for tv2_{bar_id}_!
        """
        if self.last_bar_end_ms >= bar_end_ms or self.store.has_rebalance_bar(bar_end_ms):
            return True
        bar_id = str(bar_end_ms // (3600 * 1000))
        prefix = f"tv2_{bar_id}_"

        probe_syms = []
        # 1-call immutable commission lookup discovers EVERY symbol filled since bar_end_ms
        try:
            comm_rows = self.exchange.signed_request(
                "GET",
                "/fapi/v1/income",
                {"incomeType": "COMMISSION", "startTime": bar_end_ms - 60000, "limit": 100},
            )
            if isinstance(comm_rows, list):
                for row in comm_rows:
                    s = row.get("symbol")
                    if s and s not in probe_syms:
                        probe_syms.append(s)
        except Exception:
            pass

        for s in list(account.get("positions", {}).keys())[:6]:
            if s not in probe_syms:
                probe_syms.append(s)
        if not probe_syms:
            probe_syms = ["SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT"]

        for sym in probe_syms[:12]:
            try:
                ords = self.exchange.signed_request(
                    "GET",
                    "/fapi/v1/allOrders",
                    {"symbol": sym, "startTime": bar_end_ms - 60000, "limit": 15},
                )
                if isinstance(ords, list):
                    for o in ords:
                        if str(o.get("clientOrderId", "")).startswith(prefix):
                            logger.info(f"Exchange dedup hit: bar {bar_id} already executed on {sym} ({o.get('clientOrderId')})")
                            self.last_bar_end_ms = bar_end_ms
                            self.store.set_meta("last_bar_end_ms", bar_end_ms)
                            return True
            except Exception:
                continue
        return False

    def run_reconciliation(self) -> Dict[str, Any]:
        """Runs 15-minute reconciliation & live circuit-breaker check."""
        with self._lock:
            acc = self.exchange.get_account_summary()
            oo = self.exchange.get_open_orders()
            self.last_account = acc

            risk_st = self.risk.evaluate(acc, est_unlev_vol_ann=self.last_alpha_diag.get("est_unlev_vol_ann", 0.16))
            self.last_risk_status = risk_st
            self.store.set_meta("peak_equity", self.risk.peak_equity)

            if risk_st["action"] == "FLATTEN_AND_HALT" and acc["positions"] and config.TRADING_ENABLED and not config.DRY_RUN:
                msg = "; ".join(risk_st["reasons"])
                logger.critical(f"CIRCUIT BREAKER TRIGGERED -> FLATTENING ALL POSITIONS: {msg}")
                self.store.record_risk_event("CRITICAL", "FLATTEN_AND_HALT", msg)
                self.exchange.flatten_all_positions(reason=msg)
                self.expected_targets = {}
                self.store.set_meta("expected_targets", {})
                acc = self.exchange.get_account_summary()
                oo = self.exchange.get_open_orders()
                self.last_account = acc

            recon = self.risk.check_reconciliation(acc, oo, self.expected_targets)
            self.last_recon = recon
            self.store.record_reconciliation(recon)

            if not recon["healthy"]:
                logger.warning(
                    f"Recon alert: stray_orders={recon['stray_open_orders']} "
                    f"isolated={recon['isolated_violations']} orphans={recon['orphan_symbols']} "
                    f"drift=${recon['position_drift_usd']:.2f}"
                )
                self.store.record_risk_event("WARN", "RECON_ALERT", str(recon))
            else:
                logger.info(
                    f"[RECON OK] wallet=${recon['wallet_balance']:.2f} | virtual_eq=${recon['working_equity']:.2f} "
                    f"(PnL={recon['pnl_since_start']:+.2f}, DD={recon['drawdown_pct']:.1f}%) | "
                    f"pos={recon['n_positions']} ({recon['n_long']}L/{recon['n_short']}S) | "
                    f"gross=${recon['gross_notional']:.2f} ({recon['effective_leverage']:.2f}x) | drift=${recon['position_drift_usd']:.2f}"
                )
            return recon

    def run_rebalance_cycle(self, force: bool = False) -> Dict[str, Any]:
        """Executes one complete, strictly causal 8h B_AllWeather rebalance cycle."""
        with self._lock:
            now_ms = self.exchange.now_server_ms()
            step_ms = config.REBALANCE_HOURS * 3600 * 1000
            latest_completed_bar_end_ms = (now_ms // step_ms) * step_ms

            acc = self.exchange.get_account_summary()
            self.last_account = acc

            if not force and self._bar_already_executed_on_exchange(latest_completed_bar_end_ms, acc):
                return {"status": "ALREADY_DONE", "bar_end_ms": latest_completed_bar_end_ms}

            logger.info("=" * 78)
            logger.info(
                f"STARTING TAMA v2 REBALANCE | bar_end={datetime.datetime.fromtimestamp(latest_completed_bar_end_ms/1000, tz=datetime.timezone.utc)} "
                f"| stage={config.DEPLOYMENT_STAGE} | env={config.EXECUTION_ENV}"
            )

            # 1. Enforce CROSSED margin + 10x exchange bracket across all 24 symbols
            if config.TRADING_ENABLED and not config.DRY_RUN:
                self.exchange.ensure_cross_margin_and_leverage(
                    config.CORE_24_SYMBOLS, leverage=config.EXCHANGE_LEVERAGE_BRACKET
                )
                # Clean any stale open orders before rebalancing
                if self.exchange.get_open_orders():
                    self.exchange.cancel_all_open_orders(config.CORE_24_SYMBOLS)

            # 2. Fetch 90d strictly completed 1h history -> enriched 8h tensor
            tensor = build_enriched_8h_tensor(
                self.exchange,
                symbols=config.CORE_24_SYMBOLS,
                warmup_1h_bars=config.WARMUP_1H_BARS,
                rebalance_hours=config.REBALANCE_HOURS,
                min_warmup_days=config.SIGNAL_MIN_WARMUP_DAYS,
                as_of_ms=latest_completed_bar_end_ms,
            )

            # 3. Compute exact locked B_AllWeather weights
            alpha = compute_b_allweather_weights(tensor)
            self.last_alpha_diag = alpha["diagnostics"]
            latest_w = alpha["latest_w"]
            ret_24h = alpha["ret_24h"]

            # 4. Evaluate risk circuit breakers & effective gross leverage
            risk_st = self.risk.evaluate(acc, est_unlev_vol_ann=alpha["diagnostics"]["est_unlev_vol_ann"])
            self.last_risk_status = risk_st
            self.store.set_meta("peak_equity", self.risk.peak_equity)

            # 5. Fetch live mark prices & update parallel $1,000 shadow tracker
            mark_prices = self.exchange.get_all_mark_prices()
            sh_res = self.store.update_shadow_tracker(
                bar_end_ms=latest_completed_bar_end_ms,
                target_weights=latest_w,
                mark_prices=mark_prices,
                start_equity=config.SHADOW_START_EQUITY,
                leverage=config.TARGET_GROSS_LEVERAGE,
                fee_bps_side=3.5,
            )

            # 6. Check hard halt circuit breaker
            if risk_st["action"] == "FLATTEN_AND_HALT":
                msg = "; ".join(risk_st["reasons"])
                logger.critical(f"RISK HALT DURING REBALANCE: {msg}")
                self.store.record_risk_event("CRITICAL", "REBALANCE_HALT", msg)
                if config.TRADING_ENABLED and not config.DRY_RUN and acc["positions"]:
                    self.exchange.flatten_all_positions(reason=msg)
                self.expected_targets = {}
                self.store.set_meta("expected_targets", {})
                self.last_bar_end_ms = latest_completed_bar_end_ms
                self.store.set_meta("last_bar_end_ms", latest_completed_bar_end_ms)
                return {"status": "HALTED", "risk": risk_st}

            # 7. Compute discrete Auto-24 target quantities & prioritized orders
            plan = compute_discrete_targets_and_orders(
                raw_weights=latest_w,
                mark_prices=mark_prices,
                exchange_filters=self.exchange.filters,
                current_positions=acc["positions"],
                working_equity=risk_st["working_equity"],
                target_gross_leverage=risk_st["effective_leverage"],
                ret_24h=ret_24h,
                crash_block_pct=config.SINGLE_COIN_24H_CRASH_PCT,
                slot_buffer_usd=config.SLOT_NOTIONAL_BUFFER,
                min_notl_headroom=config.MIN_NOTL_HEADROOM_MULT,
                max_side_min_notl_frac=config.MAX_SINGLE_SIDE_MIN_NOTL_FRAC,
                deadband_rel=config.REBALANCE_DEADBAND,
            )

            orders = plan["orders"]
            ps = plan["summary"]
            logger.info(
                f"[PLAN] working_eq=${ps['working_equity']:.2f} | lev={risk_st['effective_leverage']:.2f}x | "
                f"planned_gross=${ps['planned_gross_usd']:.2f} ({ps['n_long']}L/{ps['n_short']}S) | "
                f"orders={len(orders)} | deadband_skipped={plan['skipped_deadband']} | "
                f"crash_blocked={plan['blocked_crash']} | shadow_$1k=${sh_res['shadow_equity']:.2f}"
            )

            # 8. Execute prioritized orders (CLOSES/REDUCES first -> OPENS/INCREASES second)
            bar_id = str(latest_completed_bar_end_ms // (3600 * 1000))
            n_filled = 0
            n_rejected = 0
            maker_usd = 0.0
            taker_usd = 0.0
            slips = []
            exec_results = []

            for seq, od in enumerate(orders):
                cid = f"tv2_{bar_id}_{od['symbol'].replace('USDT','')[:6]}_{seq}"
                if not config.TRADING_ENABLED or config.DRY_RUN:
                    logger.info(
                        f"  [DRY/HALT] {od['action']:<10} {od['symbol']:<12} {od['side']:<4} "
                        f"qty={od['qty']} (~${od['notional_usd']:.2f}) reduceOnly={od['reduce_only']}"
                    )
                    continue

                res = self.exchange.execute_order(
                    symbol=od["symbol"],
                    side=od["side"],
                    qty=od["qty"],
                    client_order_id=cid,
                    reduce_only=od["reduce_only"],
                    use_gtx=config.USE_GTX_MAKER_FIRST,
                    gtx_wait_sec=config.GTX_WAIT_SECONDS,
                    gtx_poll_sec=config.GTX_POLL_INTERVAL_SEC,
                )
                self.store.record_order(latest_completed_bar_end_ms, cid, od["action"], res)
                exec_results.append(res)
                if res.get("filled_qty", 0.0) > 0:
                    n_filled += 1
                    maker_usd += res.get("maker_qty", 0.0) * res.get("avg_price", 0.0)
                    taker_usd += res.get("taker_qty", 0.0) * res.get("avg_price", 0.0)
                    slips.append(res.get("slippage_bps", 0.0))
                elif res.get("status") == "REJECTED":
                    n_rejected += 1
                logger.info(
                    f"  [EXEC] {od['action']:<10} {od['symbol']:<12} {od['side']:<4} "
                    f"req={od['qty']} fill={res.get('filled_qty',0)} (M={res.get('maker_qty',0)}/T={res.get('taker_qty',0)}) "
                    f"px={res.get('avg_price',0):.5g} slip={res.get('slippage_bps',0):+.2f}bp -> {res.get('status')}"
                )

            # 9. Post-rebalance immediate account sync & record expected quantities
            acc_post = self.exchange.get_account_summary()
            self.last_account = acc_post
            actual_post_qty = {s: p["qty"] for s, p in acc_post["positions"].items()}
            self.expected_targets = actual_post_qty if (config.TRADING_ENABLED and not config.DRY_RUN) else plan["target_qty"]
            self.store.set_meta("expected_targets", self.expected_targets)

            avg_slip = float(sum(slips) / len(slips)) if slips else 0.0
            self.store.record_rebalance(
                {
                    "bar_end_ms": latest_completed_bar_end_ms,
                    "stage": config.DEPLOYMENT_STAGE,
                    "working_equity": risk_st["working_equity"],
                    "exchange_margin_bal": acc_post["margin_balance"],
                    "target_leverage": risk_st["effective_leverage"],
                    "risk_action": risk_st["action"],
                    "n_orders": len(orders),
                    "n_filled": n_filled,
                    "n_rejected": n_rejected,
                    "maker_notional": maker_usd,
                    "taker_notional": taker_usd,
                    "avg_slippage_bps": avg_slip,
                    "n_long": sum(1 for p in acc_post["positions"].values() if p["qty"] > 0),
                    "n_short": sum(1 for p in acc_post["positions"].values() if p["qty"] < 0),
                    "planned_gross": acc_post["gross_notional"],
                    "details": {
                        "alpha_diag": self.last_alpha_diag,
                        "blocked_crash": plan["blocked_crash"],
                        "shadow": sh_res,
                        "dry_run": config.DRY_RUN,
                    },
                }
            )
            self.last_bar_end_ms = latest_completed_bar_end_ms
            self.store.set_meta("last_bar_end_ms", latest_completed_bar_end_ms)
            self.last_cycle_error = None

            # Run immediate reconciliation right after rebalance
            recon_post = self.risk.check_reconciliation(acc_post, self.exchange.get_open_orders(), self.expected_targets)
            self.last_recon = recon_post
            self.store.record_reconciliation(recon_post)

            logger.info(
                f"REBALANCE COMPLETE | filled={n_filled}/{len(orders)} rejected={n_rejected} "
                f"avg_slip={avg_slip:+.2f}bp | live_pos={recon_post['n_positions']} "
                f"({recon_post['n_long']}L/{recon_post['n_short']}S) | gross=${recon_post['gross_notional']:.2f} "
                f"({recon_post['effective_leverage']:.2f}x) | recon_ok={recon_post['healthy']}"
            )
            logger.info("=" * 78)
            return {"status": "COMPLETED", "plan": ps, "filled": n_filled, "rejected": n_rejected, "recon": recon_post}

    def _compute_next_rebalance_ts(self, now_sec: float) -> float:
        step_sec = config.REBALANCE_HOURS * 3600
        nxt = ((int(now_sec) // step_sec) + 1) * step_sec + config.REBALANCE_BUFFER_SEC
        self.next_rebalance_utc = datetime.datetime.fromtimestamp(nxt, tz=datetime.timezone.utc).isoformat()
        return float(nxt)

    def start(self) -> None:
        self.running = True
        logger.info(
            f"TAMA v2 Engine starting | version={config.ENGINE_VERSION} | stage={config.DEPLOYMENT_STAGE} "
            f"| env={config.EXECUTION_ENV} | trading={config.TRADING_ENABLED} | dry_run={config.DRY_RUN} "
            f"| virtual_start=${config.VIRTUAL_EQUITY_START:.2f} | lev={config.TARGET_GROSS_LEVERAGE:.1f}x CROSS"
        )

        # Startup Step 1: Immediate live account sync & reconciliation so /status is accurate within 2s of boot!
        try:
            self.run_reconciliation()
        except Exception as e:
            logger.exception(f"Startup reconciliation error: {e}")
            self.store.record_risk_event("ERROR", "STARTUP_RECON_ERROR", str(e))

        # Startup Step 2: Run rebalance immediately if latest completed 8h bar hasn't executed yet!
        step_ms = config.REBALANCE_HOURS * 3600 * 1000
        try:
            self.run_rebalance_cycle(force=False)
            self._reset_retry_state()
        except Exception as e:
            now_ms_err = self.exchange.now_server_ms()
            err_bar_ms = (now_ms_err // step_ms) * step_ms
            delay = self._compute_backoff_delay(err_bar_ms)
            self.last_cycle_error = f"Startup cycle error: {e}"
            logger.exception(f"{self.last_cycle_error} | retry #{self._bar_retry_count} in {delay:.0f}s")
            self.store.record_risk_event("ERROR", "STARTUP_CYCLE_ERROR", str(e))

        last_recon_t = time.time()
        self._compute_next_rebalance_ts(time.time())

        while self.running:
            try:
                now_sec = time.time()
                now_ms = self.exchange.now_server_ms()
                latest_bar_end_ms = (now_ms // step_ms) * step_ms
                sec_past_boundary = (now_ms - latest_bar_end_ms) / 1000.0

                # Reset backoff immediately whenever a brand-new 8h boundary arrives
                if self._failed_bar_end_ms > 0 and latest_bar_end_ms > self._failed_bar_end_ms:
                    self._reset_retry_state()

                # Trigger rebalance once >= REBALANCE_BUFFER_SEC past completed 8h boundary (respecting backoff)
                if (
                    sec_past_boundary >= config.REBALANCE_BUFFER_SEC
                    and latest_bar_end_ms > self.last_bar_end_ms
                    and now_sec >= self._next_retry_at
                ):
                    try:
                        self.run_rebalance_cycle(force=False)
                        self._reset_retry_state()
                    except Exception as e:
                        delay = self._compute_backoff_delay(latest_bar_end_ms, now_sec=now_sec)
                        self.last_cycle_error = f"Main loop error: {e}"
                        logger.exception(f"{self.last_cycle_error} | retry #{self._bar_retry_count} in {delay:.0f}s")
                        self.store.record_risk_event("ERROR", "LOOP_ERROR", str(e))
                    last_recon_t = time.time()
                    self._compute_next_rebalance_ts(time.time())

                # 15-minute continuous reconciliation & circuit-breaker check
                if (now_sec - last_recon_t) >= config.RECON_INTERVAL_SEC:
                    self.run_reconciliation()
                    last_recon_t = time.time()
                    self._compute_next_rebalance_ts(time.time())

            except Exception as e:
                self.last_cycle_error = f"Outer loop error: {e}"
                logger.exception(self.last_cycle_error)
                self.store.record_risk_event("ERROR", "OUTER_LOOP_ERROR", str(e))
                time.sleep(45)

            time.sleep(15)

    def get_telemetry(self) -> Dict[str, Any]:
        snap = self.store.get_dashboard_snapshot()
        acc = self.last_account or {}
        recon = self.last_recon or {}
        pos_list = [
            {
                "symbol": s,
                "side": "LONG" if p["qty"] > 0 else "SHORT",
                "qty": p["qty"],
                "entry_price": round(p["entry_price"], 6),
                "mark_price": round(p["mark_price"], 6),
                "notional_usd": round(p["notional"], 2),
                "unrealized_pnl_usd": round(p["unrealized_pnl"], 4),
                "isolated": p["isolated"],
            }
            for s, p in sorted(acc.get("positions", {}).items(), key=lambda kv: -kv[1]["notional"])
        ]
        return {
            "status": "HEALTHY_ONLINE" if (config.TRADING_ENABLED and not self.risk.halted) else (
                "RISK_HALTED" if self.risk.halted else "HALTED_BY_OPERATOR"
            ),
            "engine_version": config.ENGINE_VERSION,
            "deployment_stage": config.DEPLOYMENT_STAGE,
            "trading_enabled": config.TRADING_ENABLED,
            "dry_run": config.DRY_RUN,
            "environment": config.EXECUTION_ENV,
            "margin_mode": config.MARGIN_TYPE,
            "rebalance_cadence": f"{config.REBALANCE_HOURS}h (00/08/16 UTC +{config.REBALANCE_BUFFER_SEC}s)",
            "system_time_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "started_at_utc": self.started_at_utc,
            "uptime_hours": round((time.time() - self._started_mono) / 3600.0, 2),
            "next_rebalance_utc": self.next_rebalance_utc,
            "last_bar_end_utc": (
                datetime.datetime.fromtimestamp(self.last_bar_end_ms / 1000, tz=datetime.timezone.utc).isoformat()
                if self.last_bar_end_ms > 0
                else None
            ),
            "bar_freshness_ok": bool(
                self.last_bar_end_ms > 0
                and ((time.time() * 1000.0 - self.last_bar_end_ms) <= (config.REBALANCE_HOURS * 3600 + 900) * 1000.0)
            ),
            "keepalive": dict(self.keepalive_stats),
            "rebalance_retry_state": {
                "retry_count": self._bar_retry_count,
                "next_retry_utc": (
                    datetime.datetime.fromtimestamp(self._next_retry_at, tz=datetime.timezone.utc).isoformat()
                    if self._next_retry_at > time.time()
                    else None
                ),
            },
            "settings": {
                "universe_size": len(config.CORE_24_SYMBOLS),
                "target_gross_leverage": config.TARGET_GROSS_LEVERAGE,
                "exchange_leverage_bracket": config.EXCHANGE_LEVERAGE_BRACKET,
                "virtual_equity_start_usd": config.VIRTUAL_EQUITY_START,
                "testnet_baseline_wallet_usd": config.TESTNET_BASELINE_WALLET,
                "vol_target_enabled": config.VOL_TARGET_ENABLED,
                "use_gtx_maker_first": config.USE_GTX_MAKER_FIRST,
                "gtx_wait_seconds": config.GTX_WAIT_SECONDS,
                "hard_min_equity_usd": config.HARD_MIN_EQUITY_USD,
            },
            "account_metrics": {
                "exchange_wallet_balance_usdt": round(float(acc.get("wallet_balance", 0.0)), 4),
                "exchange_margin_balance_usdt": round(float(acc.get("margin_balance", 0.0)), 4),
                "exchange_unrealized_pnl_usdt": round(float(acc.get("unrealized_pnl", 0.0)), 4),
                "exchange_margin_ratio_pct": round(float(acc.get("margin_ratio_pct", 0.0)), 3),
                "working_virtual_equity_usdt": round(float(recon.get("working_equity", self.last_risk_status.get("working_equity", 0.0))), 4),
                "pnl_since_stage0_launch_usdt": round(float(recon.get("pnl_since_start", self.last_risk_status.get("pnl_since_start", 0.0))), 4),
                "virtual_roi_pct": round(
                    (float(recon.get("pnl_since_start", 0.0)) / config.VIRTUAL_EQUITY_START * 100.0)
                    if config.VIRTUAL_EQUITY_START > 0
                    else 0.0,
                    2,
                ),
                "drawdown_pct": round(float(recon.get("drawdown_pct", 0.0)), 2),
                "gross_exposure_usdt": round(float(acc.get("gross_notional", 0.0)), 2),
                "net_exposure_usdt": round(float(acc.get("net_notional", 0.0)), 2),
                "effective_leverage_on_working_eq": round(float(recon.get("effective_leverage", 0.0)), 2),
            },
            "reconciliation_health": {
                "healthy": bool(recon.get("healthy", False)),
                "n_positions": int(recon.get("n_positions", len(pos_list))),
                "n_long": int(recon.get("n_long", 0)),
                "n_short": int(recon.get("n_short", 0)),
                "stray_open_orders": int(recon.get("stray_open_orders", 0)),
                "isolated_violations": recon.get("isolated_violations", []),
                "orphan_symbols": recon.get("orphan_symbols", []),
                "position_drift_usd": round(float(recon.get("position_drift_usd", 0.0)), 4),
            },
            "alpha_diagnostics": self.last_alpha_diag,
            "execution_quality": snap["execution_quality"],
            "shadow_1000_tracker": snap["shadow_1000_tracker"],
            "total_rebalances": snap["total_rebalances"],
            "active_positions": pos_list,
            "recent_risk_events": snap["recent_risk_events"],
            "last_cycle_error": self.last_cycle_error,
        }
