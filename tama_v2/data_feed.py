"""
TAMA v2 — CAUSAL 1h->8h MARKET DATA & REAL FUNDING FEED
=======================================================
Fetches 90 days (2,160 hours) of strictly COMPLETED 1h OHLCV candles and real
historical funding settlements across all 24 core pairs directly from Binance
USDT-M Futures REST API.

Zero-Lookahead Guarantee:
  - Discards any in-progress 1h candle where close_time >= server_now_ms.
  - Truncates strictly to the latest COMPLETED 8h boundary (00:00 / 08:00 / 16:00 UTC)
    so signals are computed identically to our backtest engine!
  - Builds exact hourly Garman-Klass variance (RV_GK) and hourly market-excess
    positive return counts (POS_1H / CNT_1H) before 8h reshape aggregation.
"""
import math
import time
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, List, Any, Tuple
import numpy as np
import pandas as pd

from .exchange import BinanceFuturesExchange

logger = logging.getLogger("TAMA_V2.DATA")


def fetch_symbol_1h_history(
    ex: BinanceFuturesExchange,
    symbol: str,
    start_ms: int,
    end_ms: int,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Fetches contiguous 1h klines and real fundingRate rows in [start_ms, end_ms)."""
    k_rows = []
    cur = start_ms
    step = 3600 * 1000
    while cur < end_ms:
        data = ex.public_get(
            "/fapi/v1/klines",
            {"symbol": symbol, "interval": "1h", "startTime": cur, "endTime": end_ms - 1, "limit": 1500},
        )
        if not data:
            break
        k_rows.extend(data)
        nxt = int(data[-1][0]) + step
        if nxt <= cur or len(data) < 1000:
            break
        cur = nxt

    if not k_rows:
        df_k = pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "close_time"])
    else:
        df_k = pd.DataFrame(
            [
                (int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), int(r[6]))
                for r in k_rows
            ],
            columns=["timestamp", "open", "high", "low", "close", "close_time"],
        )
        # Strictly completed bars only!
        df_k = df_k[(df_k["timestamp"] >= start_ms) & (df_k["timestamp"] < end_ms)]
        df_k = df_k.drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)

    f_rows = []
    cur_f = start_ms - 8 * 3600 * 1000
    while cur_f < end_ms:
        fdata = ex.public_get(
            "/fapi/v1/fundingRate",
            {"symbol": symbol, "startTime": cur_f, "endTime": end_ms + 60000, "limit": 1000},
        )
        if not fdata:
            break
        f_rows.extend(fdata)
        nxt_f = int(fdata[-1]["fundingTime"]) + 1000
        if nxt_f <= cur_f or len(fdata) < 1000:
            break
        cur_f = nxt_f

    if not f_rows:
        df_f = pd.DataFrame(columns=["fundingTime", "fundingRate"])
    else:
        df_f = pd.DataFrame(
            [(int(r["fundingTime"]), float(r["fundingRate"])) for r in f_rows],
            columns=["fundingTime", "fundingRate"],
        )
        df_f = df_f.drop_duplicates("fundingTime").sort_values("fundingTime").reset_index(drop=True)

    return df_k, df_f


def build_enriched_8h_tensor(
    ex: BinanceFuturesExchange,
    symbols: List[str],
    warmup_1h_bars: int = 2160,
    rebalance_hours: int = 8,
    min_warmup_days: int = 20,
    as_of_ms: int = None,
) -> Dict[str, Any]:
    """
    Fetches 1h OHLC + funding in parallel for all symbols and aggregates into an
    exact, zero-lookahead 8h tensor matching research lib_core.load_enriched_from_1h('8h')!
    """
    t0 = time.time()
    syms = ["BTCUSDT"] + [s for s in symbols if s != "BTCUSDT"]
    server_ms = as_of_ms if as_of_ms is not None else ex.now_server_ms()

    # Latest strictly COMPLETED 8h boundary (e.g. at 08:00:20 UTC, end_ms = 08:00:00 UTC -> last 8h bar is [00:00, 08:00)!)
    step_ms = rebalance_hours * 3600 * 1000
    end_ms = (server_ms // step_ms) * step_ms
    # Make warmup_1h_bars an exact multiple of rebalance_hours
    n_8h = max(120, warmup_1h_bars // rebalance_hours)
    T1 = n_8h * rebalance_hours
    start_ms = end_ms - T1 * 3600 * 1000

    # Parallel fetch (max_workers=6 keeps Binance weight well below 600/min)
    raw: Dict[str, Tuple[pd.DataFrame, pd.DataFrame]] = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = {pool.submit(fetch_symbol_1h_history, ex, s, start_ms, end_ms): s for s in syms}
        for fut in as_completed(futs):
            sym = futs[fut]
            try:
                raw[sym] = fut.result()
            except Exception as e:
                logger.error(f"Data fetch failed for {sym}: {e}")
                raw[sym] = (
                    pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "close_time"]),
                    pd.DataFrame(columns=["fundingTime", "fundingRate"]),
                )

    ts1 = np.arange(start_ms, end_ms, 3600 * 1000, dtype=np.int64)
    assert len(ts1) == T1
    N = len(syms)
    o1 = np.full((T1, N), np.nan, dtype=np.float64)
    h1 = np.full((T1, N), np.nan, dtype=np.float64)
    l1 = np.full((T1, N), np.nan, dtype=np.float64)
    c1 = np.full((T1, N), np.nan, dtype=np.float64)
    fr1 = np.zeros((T1, N), dtype=np.float64)

    for j, s in enumerate(syms):
        df_k, df_f = raw[s]
        if len(df_k) > 0:
            tv = df_k["timestamp"].values.astype(np.int64)
            idx = (tv - start_ms) // 3600000
            ok = (idx >= 0) & (idx < T1) & ((tv - start_ms) % 3600000 == 0)
            ix = idx[ok]
            o1[ix, j] = df_k["open"].values[ok]
            h1[ix, j] = df_k["high"].values[ok]
            l1[ix, j] = df_k["low"].values[ok]
            c1[ix, j] = df_k["close"].values[ok]
        if len(df_f) > 0:
            ft = ((df_f["fundingTime"].values.astype(np.int64) + 60000) // 3600000) * 3600000
            fi = (ft - start_ms) // 3600000
            fok = (fi >= 0) & (fi < T1)
            np.add.at(fr1[:, j], fi[fok], df_f["fundingRate"].values.astype(np.float64)[fok])

    # Exact 1h microstructure matching lib_core.py
    r1 = np.full((T1, N), np.nan, dtype=np.float64)
    with np.errstate(all="ignore"):
        r1[1:] = np.clip((c1[1:] - c1[:-1]) / np.where(c1[:-1] > 0.0, c1[:-1], np.nan), -0.5, 2.0)
        r1_cnt = np.sum(np.isfinite(r1), axis=1, keepdims=True)
        ew_r1 = np.where(r1_cnt > 0, np.nansum(r1, axis=1, keepdims=True) / np.maximum(r1_cnt, 1), 0.0)
    res1 = r1 - ew_r1
    rs = np.nan_to_num(res1, 0.0)
    ok_res = np.isfinite(res1)
    ok1 = np.isfinite(c1) & (c1 > 0.0) & np.isfinite(o1) & (o1 > 0.0)

    ln2_c = 2.0 * math.log(2.0) - 1.0
    with np.errstate(all="ignore"):
        lhl = np.where(ok1 & (h1 >= l1) & (l1 > 0.0), np.log(h1 / np.maximum(l1, 1e-12)), 0.0)
        lco = np.where(ok1, np.log(c1 / np.maximum(o1, 1e-12)), 0.0)
    gk1 = np.where(ok1, np.maximum(0.5 * lhl * lhl - ln2_c * lco * lco, 0.0), np.nan)
    pos1 = (ok_res & (rs > 0.0)).astype(np.float64)
    cnt1 = ok_res.astype(np.float64)

    # Reshape into (n_8h, rebalance_hours, N)
    def rsh(x: np.ndarray) -> np.ndarray:
        return x.reshape(n_8h, rebalance_hours, N)

    ts_out = ts1.reshape(n_8h, rebalance_hours)[:, 0].copy()
    with np.errstate(all="ignore"):
        O = rsh(o1)[:, 0, :].copy()
        C = rsh(c1)[:, -1, :].copy()
        H = np.nanmax(rsh(h1), axis=1)
        L = np.nanmin(rsh(l1), axis=1)
        FR = np.sum(rsh(fr1), axis=1)
        RV_GK = np.where(np.any(np.isfinite(rsh(gk1)), axis=1), np.nansum(rsh(gk1), axis=1), np.nan)
        POS_1H = np.sum(rsh(pos1), axis=1)
        CNT_1H = np.sum(rsh(cnt1), axis=1)

    bars_per_day = 24.0 / rebalance_hours
    ok_out = np.isfinite(C) & (C > 0.0) & np.isfinite(O) & (O > 0.0)
    min_warm = int(round(min_warmup_days * bars_per_day))
    VALID = ok_out & (np.cumsum(ok_out, axis=0) >= min_warm)

    logger.info(
        f"Fetched {N} coins x {T1} 1h bars -> {n_8h} {rebalance_hours}h bars in {time.time()-t0:.2f}s "
        f"(active={int(VALID[-1].sum())}/{N}, bar_end={pd.to_datetime(end_ms, unit='ms', utc=True)})"
    )
    return {
        "ts": ts_out,
        "bar_end_ms": int(end_ms),
        "syms": syms,
        "bars_per_day": bars_per_day,
        "T": n_8h,
        "N": N,
        "O": O,
        "H": H,
        "L": L,
        "C": C,
        "FR": FR,
        "RV_GK": RV_GK,
        "POS_1H": POS_1H,
        "CNT_1H": CNT_1H,
        "VALID": VALID,
    }
