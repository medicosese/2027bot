"""
TAMA v2 — HARDENED BINANCE USDT-M FUTURES REST BRIDGE & GTX->IOC ROUTER
=======================================================================
Features:
  - Automatic server clock sync (-1021 recovery) & X-MBX-USED-WEIGHT-1M pacing
  - Live exchangeInfo precision cache (minNotional, stepSize, tickSize, minQty, status)
  - Enforces CROSSED margin + 10x exchange leverage bracket (gives margin headroom for 5x gross)
  - Idempotent deterministic clientOrderId (prevents duplicate/pyramiding orders across restarts!)
  - GTX Post-Only Maker-First router (waits up to GTX_WAIT_SECONDS at Best Bid/Ask) with
    automatic dust-remainder guard + IOC/MARKET fallback for residual qty >= minNotional!
  - Full reduceOnly close handling & Binance algo-order cancellation support.
"""
import hmac
import hashlib
import time
import math
import logging
from decimal import Decimal, ROUND_FLOOR, ROUND_CEILING
from typing import Dict, List, Optional, Tuple, Any
from urllib.parse import urlencode
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger("TAMA_V2.EXCHANGE")


class BinanceFuturesExchange:
    MAINNET_REST = "https://fapi.binance.com"
    TESTNET_REST = "https://testnet.binancefuture.com"

    def __init__(self, api_key: str, api_secret: str, use_testnet: bool = True):
        self.api_key = api_key.strip()
        self.api_secret = api_secret.strip()
        self.use_testnet = bool(use_testnet)
        self.base_url = self.TESTNET_REST if self.use_testnet else self.MAINNET_REST

        self.session = requests.Session()
        retries = Retry(
            total=3,
            backoff_factor=0.6,
            status_forcelist=[500, 502, 503, 504],
            allowed_methods=["GET"],
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retries, pool_connections=16, pool_maxsize=16)
        self.session.mount("https://", adapter)

        self._time_offset_ms = 0
        self._last_time_sync = 0.0
        self.filters: Dict[str, Dict[str, Any]] = {}
        self.margin_configured: set = set()

        self.sync_time(force=True)
        self.refresh_exchange_info()

    # ── CLOCK & HTTP LAYER ──────────────────────────────────────────────────
    def sync_time(self, force: bool = False) -> None:
        now = time.time()
        if not force and (now - self._last_time_sync) < 300:
            return
        try:
            r = self.session.get(f"{self.base_url}/fapi/v1/time", timeout=10)
            if r.status_code == 200:
                server_ms = int(r.json()["serverTime"])
                self._time_offset_ms = server_ms - int(time.time() * 1000)
                self._last_time_sync = now
        except Exception as e:
            logger.warning(f"Clock sync failed: {e}")

    def now_server_ms(self) -> int:
        self.sync_time(force=False)
        return int(time.time() * 1000) + self._time_offset_ms

    def _sign(self, params: Dict[str, Any]) -> str:
        qs = urlencode(params)
        return hmac.new(self.api_secret.encode("utf-8"), qs.encode("utf-8"), hashlib.sha256).hexdigest()

    def public_get(self, endpoint: str, params: Optional[Dict[str, Any]] = None, timeout: int = 15) -> Any:
        url = f"{self.base_url}{endpoint}"
        for attempt in range(4):
            try:
                r = self.session.get(url, params=params or {}, timeout=timeout)
                used = r.headers.get("X-MBX-USED-WEIGHT-1M")
                if used and int(used) > 1800:
                    time.sleep(5.0)
                if r.status_code in (429, 418):
                    wait = float(r.headers.get("Retry-After", "10"))
                    logger.warning(f"Rate limit {r.status_code} on {endpoint}, sleeping {wait}s")
                    time.sleep(wait + 1.0)
                    continue
                if r.status_code == 451:
                    raise RuntimeError(f"HTTP 451 Geo-Restricted on {url}")
                r.raise_for_status()
                return r.json()
            except Exception as e:
                if attempt == 3:
                    raise
                time.sleep(0.8 * (attempt + 1))
        return None

    def signed_request(
        self,
        method: str,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None,
        max_retries: int = 3,
    ) -> Any:
        url = f"{self.base_url}{endpoint}"
        headers = {"X-MBX-APIKEY": self.api_key}
        for attempt in range(max_retries):
            req_p = dict(params or {})
            req_p["timestamp"] = self.now_server_ms()
            req_p["recvWindow"] = 10000
            req_p["signature"] = self._sign(req_p)
            try:
                if method == "GET":
                    r = self.session.get(url, params=req_p, headers=headers, timeout=15)
                elif method == "POST":
                    r = self.session.post(url, params=req_p, headers=headers, timeout=15)
                elif method == "DELETE":
                    r = self.session.delete(url, params=req_p, headers=headers, timeout=15)
                else:
                    raise ValueError(f"Unsupported HTTP method: {method}")

                used = r.headers.get("X-MBX-USED-WEIGHT-1M")
                if used and int(used) > 1800:
                    time.sleep(4.0)

                data = r.json()
                if isinstance(data, dict) and "code" in data and data["code"] != 200:
                    code = int(data["code"])
                    if code == -1021:
                        self.sync_time(force=True)
                        continue
                    if code in (-1001, -1003) and attempt < max_retries - 1:
                        time.sleep(1.5 * (attempt + 1))
                        continue
                    return data
                return data
            except Exception as e:
                logger.warning(f"Signed {method} {endpoint} failed (try {attempt+1}): {e}")
                if attempt == max_retries - 1:
                    return {"code": -1, "msg": str(e)}
                time.sleep(1.0 * (attempt + 1))
        return {"code": -1, "msg": "Max retries exceeded"}

    # ── EXCHANGE METADATA & PRECISION ───────────────────────────────────────
    def refresh_exchange_info(self) -> None:
        info = self.public_get("/fapi/v1/exchangeInfo")
        parsed: Dict[str, Dict[str, Any]] = {}
        for s in info.get("symbols", []):
            if s.get("contractType") != "PERPETUAL" or s.get("quoteAsset") != "USDT":
                continue
            sym = s["symbol"]
            rec = {
                "status": s.get("status", "UNKNOWN"),
                "tickSize": "0.0001",
                "stepSize": "0.001",
                "minQty": 0.001,
                "minNotional": 5.0,
            }
            for f in s.get("filters", []):
                ft = f["filterType"]
                if ft == "PRICE_FILTER":
                    rec["tickSize"] = str(f["tickSize"])
                elif ft == "LOT_SIZE":
                    rec["stepSize"] = str(f["stepSize"])
                    rec["minQty"] = float(f["minQty"])
                elif ft == "MIN_NOTIONAL":
                    rec["minNotional"] = float(f.get("notional", 5.0))
            parsed[sym] = rec
        self.filters = parsed
        logger.info(f"Loaded exchangeInfo filters for {len(parsed)} USDT-M perpetuals ({self.base_url})")

    def round_qty(self, symbol: str, qty: float, mode: str = "floor") -> float:
        f = self.filters.get(symbol)
        if not f or qty <= 0:
            return 0.0
        step = Decimal(f["stepSize"]).normalize()
        q = Decimal(str(qty))
        rounding = ROUND_CEILING if mode == "ceil" else ROUND_FLOOR
        rounded = (q / step).to_integral_value(rounding=rounding) * step
        return float(rounded)

    def format_qty(self, symbol: str, qty: float) -> str:
        f = self.filters.get(symbol)
        if not f:
            return f"{qty:.4f}"
        step = Decimal(f["stepSize"]).normalize()
        q = Decimal(str(max(0.0, qty)))
        rounded = (q / step).to_integral_value(rounding=ROUND_FLOOR) * step
        return format(rounded, "f")

    def format_price(self, symbol: str, price: float, side: str = "BUY") -> str:
        f = self.filters.get(symbol)
        if not f:
            return f"{price:.4f}"
        tick = Decimal(f["tickSize"]).normalize()
        p = Decimal(str(price))
        # For BUY post-only, floor to tick so we never cross ask; for SELL, ceil to tick so we never cross bid
        rounding = ROUND_FLOOR if side == "BUY" else ROUND_CEILING
        rounded = (p / tick).to_integral_value(rounding=rounding) * tick
        return format(rounded, "f")

    # ── ACCOUNT & POSITION QUERIES ──────────────────────────────────────────
    def get_account_summary(self) -> Dict[str, Any]:
        acc = self.signed_request("GET", "/fapi/v2/account")
        if not isinstance(acc, dict) or "totalWalletBalance" not in acc:
            raise RuntimeError(f"Failed to query /fapi/v2/account: {acc}")
        wallet = float(acc.get("totalWalletBalance", 0.0))
        margin_bal = float(acc.get("totalMarginBalance", 0.0))
        avail = float(acc.get("availableBalance", 0.0))
        unpnl = float(acc.get("totalUnrealizedProfit", 0.0))
        maint = float(acc.get("totalMaintMargin", 0.0))
        init_m = float(acc.get("totalPositionInitialMargin", 0.0))
        margin_ratio_pct = (maint / margin_bal * 100.0) if margin_bal > 1e-6 else 0.0

        positions: Dict[str, Dict[str, float]] = {}
        gross_notl = 0.0
        net_notl = 0.0
        for p in acc.get("positions", []):
            amt = float(p.get("positionAmt", 0.0))
            if abs(amt) > 0.0:
                sym = p["symbol"]
                entry = float(p.get("entryPrice", 0.0))
                up = float(p.get("unrealizedProfit", 0.0))
                notl = abs(float(p.get("notional", amt * entry)))
                mark = (notl / abs(amt)) if abs(amt) > 0 else entry
                positions[sym] = {
                    "qty": amt,
                    "entry_price": entry,
                    "mark_price": mark,
                    "notional": notl,
                    "signed_notional": amt * mark,
                    "unrealized_pnl": up,
                    "isolated": bool(p.get("isolated", False)),
                    "leverage": int(float(p.get("leverage", 1))),
                }
                gross_notl += notl
                net_notl += amt * mark

        return {
            "wallet_balance": wallet,
            "margin_balance": margin_bal,
            "available_balance": avail,
            "unrealized_pnl": unpnl,
            "maint_margin": maint,
            "position_initial_margin": init_m,
            "margin_ratio_pct": margin_ratio_pct,
            "gross_notional": gross_notl,
            "net_notional": net_notl,
            "positions": positions,
            "server_time_ms": self.now_server_ms(),
        }

    def get_open_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        params = {"symbol": symbol} if symbol else {}
        res = self.signed_request("GET", "/fapi/v1/openOrders", params)
        return res if isinstance(res, list) else []

    def get_book_ticker(self, symbol: str) -> Tuple[float, float]:
        r = self.public_get("/fapi/v1/ticker/bookTicker", {"symbol": symbol})
        return float(r["bidPrice"]), float(r["askPrice"])

    def get_all_mark_prices(self) -> Dict[str, float]:
        arr = self.public_get("/fapi/v1/premiumIndex")
        return {x["symbol"]: float(x["markPrice"]) for x in arr if "symbol" in x and "markPrice" in x}

    def get_recent_income(self, start_time_ms: int, limit: int = 1000) -> List[Dict[str, Any]]:
        res = self.signed_request("GET", "/fapi/v1/income", {"startTime": start_time_ms, "limit": limit})
        return res if isinstance(res, list) else []

    # ── MARGIN & LEVERAGE CONFIGURATION ─────────────────────────────────────
    def ensure_cross_margin_and_leverage(self, symbols: List[str], leverage: int = 10) -> None:
        """Guarantees CROSSED margin + target exchange bracket on every tradable symbol."""
        for sym in symbols:
            if sym in self.margin_configured:
                continue
            if sym not in self.filters or self.filters[sym]["status"] != "TRADING":
                continue
            # Set CROSSED margin (code -4046 = already CROSSED -> OK!)
            r_m = self.signed_request("POST", "/fapi/v1/marginType", {"symbol": sym, "marginType": "CROSSED"})
            if isinstance(r_m, dict) and r_m.get("code") not in (None, 200, -4046):
                logger.warning(f"marginType CROSSED {sym}: {r_m}")
            r_l = self.signed_request("POST", "/fapi/v1/leverage", {"symbol": sym, "leverage": int(leverage)})
            if isinstance(r_l, dict) and "leverage" not in r_l:
                logger.warning(f"leverage {leverage}x {sym}: {r_l}")
            self.margin_configured.add(sym)

    # ── ORDER ROUTER: GTX MAKER-FIRST -> IOC/MARKET FALLBACK + DUST GUARD ───
    def cancel_order(self, symbol: str, order_id: int) -> Any:
        return self.signed_request("DELETE", "/fapi/v1/order", {"symbol": symbol, "orderId": order_id})

    def get_order(self, symbol: str, order_id: int) -> Dict[str, Any]:
        res = self.signed_request("GET", "/fapi/v1/order", {"symbol": symbol, "orderId": order_id})
        return res if isinstance(res, dict) else {}

    def execute_order(
        self,
        symbol: str,
        side: str,
        qty: float,
        client_order_id: str,
        reduce_only: bool = False,
        use_gtx: bool = True,
        gtx_wait_sec: int = 45,
        gtx_poll_sec: int = 3,
    ) -> Dict[str, Any]:
        """
        Production order router:
          1. Validates quantity precision and MIN_NOTIONAL (unless reduce_only).
          2. If use_gtx=True: posts GTX post-only limit at Best Bid (BUY) / Best Ask (SELL),
             waits up to gtx_wait_sec for passive maker fill (2 bp fee, 0 spread crossing).
          3. Cancels any unfilled remainder cleanly.
          4. DUST-REMAINDER GUARD: if remaining notional < minNotional (and not reduce_only),
             accepts partial fill cleanly without firing a guaranteed -4164 dust order!
          5. Sweeps any remaining valid qty via MARKET order to guarantee rebalance completion.
        Returns complete execution telemetry including realized slippage vs arrival mid-price!
        """
        f = self.filters.get(symbol)
        if not f:
            return {"status": "SKIPPED", "reason": "unknown_symbol", "filled_qty": 0.0}

        q_clean = self.round_qty(symbol, qty, mode="floor")
        if q_clean < f["minQty"]:
            return {"status": "SKIPPED", "reason": "below_min_qty", "filled_qty": 0.0}

        bid0, ask0 = self.get_book_ticker(symbol)
        arrival_mid = 0.5 * (bid0 + ask0)
        min_notl = f["minNotional"]

        if not reduce_only and (q_clean * arrival_mid) < min_notl:
            return {"status": "SKIPPED", "reason": "below_min_notional", "filled_qty": 0.0}

        maker_filled = 0.0
        maker_quote = 0.0
        taker_filled = 0.0
        taker_quote = 0.0
        reject_code = None

        # Step 1: GTX Maker-First Attempt
        if use_gtx and gtx_wait_sec > 0:
            limit_px_str = self.format_price(symbol, bid0 if side == "BUY" else ask0, side=side)
            params = {
                "symbol": symbol,
                "side": side,
                "type": "LIMIT",
                "timeInForce": "GTX",
                "quantity": self.format_qty(symbol, q_clean),
                "price": limit_px_str,
                "newClientOrderId": f"{client_order_id}m"[:35],
            }
            if reduce_only:
                params["reduceOnly"] = "true"

            resp = self.signed_request("POST", "/fapi/v1/order", params)
            oid = resp.get("orderId") if isinstance(resp, dict) else None
            if oid is not None:
                deadline = time.time() + gtx_wait_sec
                cur_status = resp.get("status", "NEW")
                while time.time() < deadline and cur_status in ("NEW", "PARTIALLY_FILLED"):
                    time.sleep(min(gtx_poll_sec, max(0.5, deadline - time.time())))
                    od = self.get_order(symbol, int(oid))
                    cur_status = od.get("status", cur_status)
                    maker_filled = float(od.get("executedQty", 0.0))
                    maker_quote = float(od.get("cumQuote", 0.0))
                    if cur_status == "FILLED":
                        break
                if cur_status in ("NEW", "PARTIALLY_FILLED"):
                    self.cancel_order(symbol, int(oid))
                    od = self.get_order(symbol, int(oid))
                    maker_filled = float(od.get("executedQty", maker_filled))
                    maker_quote = float(od.get("cumQuote", maker_quote))
            else:
                code = resp.get("code") if isinstance(resp, dict) else None
                # -5022 = GTX Post-Only would immediately match -> cleanly fall through to taker!
                # -2022 = ReduceOnly rejected (already closed) -> done!
                if code == -2022:
                    return {
                        "status": "ALREADY_CLOSED",
                        "symbol": symbol,
                        "side": side,
                        "filled_qty": 0.0,
                        "maker_qty": 0.0,
                        "taker_qty": 0.0,
                        "avg_price": arrival_mid,
                        "arrival_mid": arrival_mid,
                        "slippage_bps": 0.0,
                    }
                if code not in (-5022, None):
                    reject_code = code
                    logger.warning(f"GTX {symbol} {side} rejected code={code}: {resp.get('msg')}")

        # Step 2: Check residual & Dust-Remainder Guard
        rem_qty = self.round_qty(symbol, max(0.0, q_clean - maker_filled), mode="floor")
        if rem_qty >= f["minQty"]:
            bid1, ask1 = self.get_book_ticker(symbol)
            mid1 = 0.5 * (bid1 + ask1)
            if (not reduce_only) and (rem_qty * mid1 < min_notl):
                # Dust guard: do NOT fire a guaranteed -4164 dust order!
                logger.info(f"Dust-remainder guard {symbol}: maker filled {maker_filled}, residual ${rem_qty*mid1:.2f} < ${min_notl}")
            else:
                m_params = {
                    "symbol": symbol,
                    "side": side,
                    "type": "MARKET",
                    "quantity": self.format_qty(symbol, rem_qty),
                    "newClientOrderId": f"{client_order_id}t"[:35],
                }
                if reduce_only:
                    m_params["reduceOnly"] = "true"
                m_resp = self.signed_request("POST", "/fapi/v1/order", m_params)
                if isinstance(m_resp, dict) and m_resp.get("orderId") is not None:
                    # Query filled avgPrice cleanly (brief retry if exchange matching lags < 0.75s)
                    od_m = m_resp
                    for _poll in range(3):
                        od_m = self.get_order(symbol, int(m_resp["orderId"]))
                        if float(od_m.get("executedQty", 0.0)) > 0.0 or od_m.get("status") in ("FILLED", "CANCELED", "EXPIRED"):
                            break
                        time.sleep(0.25)
                    taker_filled = float(od_m.get("executedQty", m_resp.get("executedQty", 0.0)))
                    taker_quote = float(od_m.get("cumQuote", m_resp.get("cumQuote", 0.0)))
                    if taker_filled > 0 and taker_quote <= 0:
                        ap = float(od_m.get("avgPrice", mid1)) or mid1
                        taker_quote = taker_filled * ap
                else:
                    code = m_resp.get("code") if isinstance(m_resp, dict) else -1
                    if code != -2022:
                        reject_code = code
                        logger.error(f"MARKET fallback {symbol} {side} qty={rem_qty} failed: {m_resp}")

        tot_qty = maker_filled + taker_filled
        tot_quote = maker_quote + taker_quote
        avg_px = (tot_quote / tot_qty) if tot_qty > 0 else arrival_mid
        # Signed adverse slippage vs arrival mid in bps (+ = paid worse than mid, - = price improvement!)
        if tot_qty > 0 and arrival_mid > 0:
            slip_bps = ((avg_px - arrival_mid) / arrival_mid * 10000.0) if side == "BUY" else ((arrival_mid - avg_px) / arrival_mid * 10000.0)
        else:
            slip_bps = 0.0

        status = "FILLED" if tot_qty >= q_clean * 0.95 else ("PARTIAL" if tot_qty > 0 else "REJECTED")
        return {
            "status": status,
            "symbol": symbol,
            "side": side,
            "requested_qty": q_clean,
            "filled_qty": tot_qty,
            "maker_qty": maker_filled,
            "taker_qty": taker_filled,
            "notional_usd": tot_quote,
            "avg_price": avg_px,
            "arrival_mid": arrival_mid,
            "slippage_bps": slip_bps,
            "reduce_only": reduce_only,
            "reject_code": reject_code,
        }

    # ── EMERGENCY FLATTEN & CANCEL ALL ──────────────────────────────────────
    def cancel_all_open_orders(self, symbols: Optional[List[str]] = None) -> int:
        cancelled = 0
        open_orders = self.get_open_orders()
        touched = set(o["symbol"] for o in open_orders)
        if symbols:
            touched.update(symbols)
        for sym in sorted(touched):
            r = self.signed_request("DELETE", "/fapi/v1/allOpenOrders", {"symbol": sym})
            if isinstance(r, dict) and r.get("code") == 200:
                cancelled += 1
        # Also sweep Binance conditional/algo open orders if any exist
        algos = self.signed_request("GET", "/fapi/v1/openAlgoOrders")
        if isinstance(algos, list):
            for ao in algos:
                aid = ao.get("algoId")
                sym = ao.get("symbol")
                if aid and sym:
                    self.signed_request("DELETE", "/fapi/v1/algoOrder", {"symbol": sym, "algoId": aid})
                    cancelled += 1
        return cancelled

    def flatten_all_positions(self, reason: str = "EMERGENCY") -> List[Dict[str, Any]]:
        self.cancel_all_open_orders()
        acc = self.get_account_summary()
        results = []
        ts_tag = str(int(time.time()))[-6:]
        for sym, pos in acc["positions"].items():
            qty = pos["qty"]
            if abs(qty) <= 0:
                continue
            side = "SELL" if qty > 0 else "BUY"
            res = self.execute_order(
                symbol=sym,
                side=side,
                qty=abs(qty),
                client_order_id=f"tv2_fl_{ts_tag}_{sym[:6]}",
                reduce_only=True,
                use_gtx=False,
            )
            logger.warning(f"FLATTEN ({reason}) {sym} {side} {abs(qty)} -> {res.get('status')}")
            results.append(res)
        return results
