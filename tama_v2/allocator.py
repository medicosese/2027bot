"""
TAMA v2 — DYNAMIC AUTO-24 DISCRETE PORTFOLIO ALLOCATOR ($20 -> $30,000)
=======================================================================
Exact production translation of our verified discrete 1h allocator:
  - Reads live per-symbol MIN_NOTIONAL ($5 alts / $20 ETH / $50 BTC) and LOT_SIZE stepSize.
  - Dynamically skips any coin whose MIN_NOTIONAL > 40% of one side's budget (so a $20 @ 5x
    account automatically trades $5-tier alts, unlocking ETH/BTC seamlessly as equity grows!).
  - Preserves exact B_AllWeather long/short gross split via greedy cardinality selection.
  - Enforces single-coin 24h flash-crash LONG block (> -35% drop).
  - Applies 1.4% hysteresis deadband + MIN_NOTIONAL order-delta filter (full closes always
    execute via reduceOnly=True with zero MIN_NOTIONAL restriction!).
  - Orders executions CLOSES & REDUCTIONS FIRST, then OPENS & INCREASES SECOND so free cross
    margin is always released before new risk is drawn.
"""
import math
from decimal import Decimal, ROUND_FLOOR, ROUND_CEILING
from typing import Dict, List, Any


def _round_step(qty: float, step_str: str, mode: str = "floor") -> float:
    if qty <= 0:
        return 0.0
    step = Decimal(step_str).normalize()
    q = Decimal(str(qty))
    r_mode = ROUND_CEILING if mode == "ceil" else ROUND_FLOOR
    return float((q / step).to_integral_value(rounding=r_mode) * step)


def compute_discrete_targets_and_orders(
    raw_weights: Dict[str, float],
    mark_prices: Dict[str, float],
    exchange_filters: Dict[str, Dict[str, Any]],
    current_positions: Dict[str, Dict[str, float]],
    working_equity: float,
    target_gross_leverage: float,
    ret_24h: Dict[str, float] = None,
    crash_block_pct: float = 35.0,
    slot_buffer_usd: float = 6.20,
    min_notl_headroom: float = 1.06,
    max_side_min_notl_frac: float = 0.40,
    deadband_rel: float = 0.014,
) -> Dict[str, Any]:
    """
    Computes exact target quantities and prioritized execution order plan:
      priority 0 = full closes (reduceOnly=True)
      priority 1 = partial reductions (reduceOnly=True)
      priority 2 = flips (split into close then open, or direct)
      priority 3 = new opens & increases
    """
    ret_24h = ret_24h or {}
    target_gross_usd = max(0.0, working_equity * target_gross_leverage)

    # Filter tradable symbols with valid price and apply crash guard on longs
    w_clean: Dict[str, float] = {}
    blocked_crash: List[str] = []
    for sym, w in raw_weights.items():
        if not math.isfinite(w) or abs(w) < 0.004:
            continue
        f = exchange_filters.get(sym)
        px = mark_prices.get(sym, 0.0)
        if not f or f.get("status") != "TRADING" or px <= 0.0:
            continue
        # Single-coin crash/delisting guard: block LONG if coin dropped > crash_block_pct in 24h
        if w > 0.0 and ret_24h.get(sym, 0.0) <= -(crash_block_pct / 100.0):
            blocked_crash.append(sym)
            continue
        w_clean[sym] = float(w)

    sum_l_all = sum(w for w in w_clean.values() if w > 0.0)
    sum_s_all = sum(-w for w in w_clean.values() if w < 0.0)
    tot_all = sum_l_all + sum_s_all
    long_frac = (sum_l_all / tot_all) if tot_all > 1e-8 else 0.5
    short_frac = 1.0 - long_frac

    l_budget = target_gross_usd * long_frac
    s_budget = target_gross_usd * short_frac

    # Eligible longs & shorts passing the 40% single-side MIN_NOTIONAL screen
    longs = sorted(
        [
            (sym, w)
            for sym, w in w_clean.items()
            if w > 0.0 and exchange_filters[sym]["minNotional"] <= max_side_min_notl_frac * max(l_budget, 0.0)
        ],
        key=lambda x: x[1],
        reverse=True,
    )
    shorts = sorted(
        [
            (sym, -w)
            for sym, w in w_clean.items()
            if w < 0.0 and exchange_filters[sym]["minNotional"] <= max_side_min_notl_frac * max(s_budget, 0.0)
        ],
        key=lambda x: x[1],
        reverse=True,
    )

    def _allocate_side(candidates: List[tuple], budget: float, sign: float) -> Dict[str, float]:
        if not candidates or budget < 5.20:
            return {}
        k_max = min(len(candidates), max(1, int(budget / slot_buffer_usd)))
        selected = list(candidates[:k_max])
        # Iterative pruning if any selected coin falls below minNotional * headroom
        for _ in range(10):
            sw = sum(w for _, w in selected)
            if sw <= 1e-9 or not selected:
                return {}
            dropped = False
            for idx in range(len(selected) - 1, -1, -1):
                sym, w = selected[idx]
                dn = budget * (w / sw)
                if dn < exchange_filters[sym]["minNotional"] * min_notl_headroom:
                    selected.pop(idx)
                    dropped = True
                    break
            if not dropped:
                break
        sw = sum(w for _, w in selected)
        if sw <= 1e-9:
            return {}
        return {sym: sign * budget * (w / sw) for sym, w in selected}

    tgt_notl: Dict[str, float] = {}
    tgt_notl.update(_allocate_side(longs, l_budget, +1.0))
    tgt_notl.update(_allocate_side(shorts, s_budget, -1.0))

    # Quantize target notional to exact Binance stepSize
    target_qty: Dict[str, float] = {}
    all_syms = sorted(set(tgt_notl.keys()) | set(current_positions.keys()))
    for sym in all_syms:
        tn = tgt_notl.get(sym, 0.0)
        px = mark_prices.get(sym, 0.0)
        f = exchange_filters.get(sym)
        if tn == 0.0 or px <= 0.0 or not f:
            target_qty[sym] = 0.0
            continue
        step_str = f["stepSize"]
        min_notl = f["minNotional"]
        min_qty = f["minQty"]
        rq = _round_step(abs(tn) / px, step_str, mode="floor")
        if rq * px < min_notl or rq < min_qty:
            rq_up = _round_step(max(min_notl / px, min_qty), step_str, mode="ceil")
            if rq_up * px <= abs(tn) * 1.25:
                rq = rq_up
            else:
                rq = 0.0
        target_qty[sym] = rq if tn > 0.0 else -rq

    # Build prioritized order plan with hysteresis deadband & reduceOnly rules
    orders: List[Dict[str, Any]] = []
    skipped_deadband = 0
    for sym in all_syms:
        cur_q = float(current_positions.get(sym, {}).get("qty", 0.0))
        tq = float(target_qty.get(sym, 0.0))
        px = mark_prices.get(sym, current_positions.get(sym, {}).get("mark_price", 0.0))
        f = exchange_filters.get(sym)
        if px <= 0.0 or not f:
            continue
        dq = tq - cur_q
        if abs(dq) < f["minQty"]:
            continue

        dn = abs(dq) * px
        min_notl = f["minNotional"]

        # Case 1: Full close -> ALWAYS execute reduceOnly (zero MIN_NOTIONAL block!)
        if tq == 0.0 and cur_q != 0.0:
            orders.append({
                "priority": 0,
                "action": "CLOSE",
                "symbol": sym,
                "side": "SELL" if cur_q > 0 else "BUY",
                "qty": abs(cur_q),
                "notional_usd": abs(cur_q) * px,
                "reduce_only": True,
                "cur_qty": cur_q,
                "target_qty": 0.0,
            })
            continue

        # Case 2: Side flip (long -> short or short -> long): emit reduceOnly CLOSE first, then OPEN!
        if cur_q != 0.0 and ((cur_q > 0 and tq < 0) or (cur_q < 0 and tq > 0)):
            orders.append({
                "priority": 0,
                "action": "FLIP_CLOSE",
                "symbol": sym,
                "side": "SELL" if cur_q > 0 else "BUY",
                "qty": abs(cur_q),
                "notional_usd": abs(cur_q) * px,
                "reduce_only": True,
                "cur_qty": cur_q,
                "target_qty": 0.0,
            })
            if abs(tq) * px >= min_notl:
                orders.append({
                    "priority": 2,
                    "action": "FLIP_OPEN",
                    "symbol": sym,
                    "side": "BUY" if tq > 0 else "SELL",
                    "qty": abs(tq),
                    "notional_usd": abs(tq) * px,
                    "reduce_only": False,
                    "cur_qty": 0.0,
                    "target_qty": tq,
                })
            continue

        # Case 3: Same-side adjustment (open, increase, or partial reduce)
        # Note: Only FULL closes (Case 1 & Case 2) are exempt from Binance's MIN_NOTIONAL (-4164);
        # partial REDUCE orders must also satisfy ord_notl >= min_notl!
        rel_diff = abs(tq * px - cur_q * px) / max(target_gross_usd, 1.0)
        is_reduce = abs(tq) < abs(cur_q)
        q_ord = _round_step(abs(dq), f["stepSize"], mode="floor")
        ord_notl = q_ord * px
        if rel_diff < deadband_rel or q_ord < f["minQty"] or ord_notl < min_notl:
            skipped_deadband += 1
            continue

        orders.append({
            "priority": 1 if is_reduce else 3,
            "action": "REDUCE" if is_reduce else ("OPEN" if cur_q == 0.0 else "INCREASE"),
            "symbol": sym,
            "side": "BUY" if dq > 0 else "SELL",
            "qty": q_ord,
            "notional_usd": ord_notl,
            "reduce_only": is_reduce,
            "cur_qty": cur_q,
            "target_qty": tq,
        })

    orders.sort(key=lambda o: (o["priority"], -o["notional_usd"]))

    planned_gross = sum(abs(target_qty[s]) * mark_prices.get(s, 0.0) for s in target_qty if target_qty[s] != 0.0)
    planned_long = sum(target_qty[s] * mark_prices.get(s, 0.0) for s in target_qty if target_qty[s] > 0.0)
    planned_short = sum(-target_qty[s] * mark_prices.get(s, 0.0) for s in target_qty if target_qty[s] < 0.0)
    n_long = sum(1 for q in target_qty.values() if q > 0.0)
    n_short = sum(1 for q in target_qty.values() if q < 0.0)

    return {
        "target_qty": {s: q for s, q in target_qty.items() if q != 0.0},
        "target_notional": {s: tgt_notl[s] for s in tgt_notl if target_qty.get(s, 0.0) != 0.0},
        "orders": orders,
        "blocked_crash": blocked_crash,
        "skipped_deadband": skipped_deadband,
        "summary": {
            "working_equity": working_equity,
            "target_gross_usd": target_gross_usd,
            "planned_gross_usd": planned_gross,
            "planned_long_usd": planned_long,
            "planned_short_usd": planned_short,
            "planned_leverage": (planned_gross / working_equity) if working_equity > 0 else 0.0,
            "n_long": n_long,
            "n_short": n_short,
            "n_total": n_long + n_short,
        },
    }
