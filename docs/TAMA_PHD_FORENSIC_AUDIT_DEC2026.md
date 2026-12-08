# TAMA Live Trading Bot — PhD-Level Forensic Quantitative & Systems Audit

**Audit Date:** December 7, 2026  
**Audited Codebase:** `F:\dr tanveer trdaing\tama_live_bot` (commit `2337f90`, branch `main`)  
**Live Deployment:** `https://tama-live-bot.onrender.com/` (Binance USDT-M Futures Testnet)  
**Historical Dataset:** `2020-10-09 00:00 UTC` to `2026-12-07 12:00 UTC` (**6.16 years**, **216,044 aligned 15m bars × 5 assets = 1,080,220 bars**, plus **33,835 real historical Binance Futures funding observations**)  
**Live Forward-Test Window:** `2026-10-20 00:00 UTC` to `2026-12-07 12:18 UTC` (**48.5 days**, **1,454 fills**, **357 orders**, **\$816,968.37 volume**, reconciled to **`$0.0000` discrepancy**)  
**Audit Action Mode:** Strictly read-only (zero modifications made to bot code, live positions, or GitHub)

---

> [!CAUTION]
> **EXECUTIVE VERDICT — DO NOT DEPLOY REAL CAPITAL ON THE CURRENT `15m` BOT**
>
> 1. **Every prior backtest was completely fabricated by a single catastrophic bug.** The original 4-year backtest (`$1,000 -> $2.15B`, Sharpe `8.46`), the October 6-year audit (`$50 -> $2.53M`, PF `2.46`), and the November Flash stress test (`$1,000 -> $1.58 quintillion` uncapped / `$10k -> $1.92M` capped, Sharpe `4.28`) **all** share an identical **Supertrend flip stop-loss inversion + same-bar lookahead bug**. Across the 6-year ledger's `19,159` trades, **`8,521` trades (`44.48%`) exited at physically impossible prices strictly outside the candle's `[low, high]` range**, fabricating **`+$2,769,844.12`** in fake profit while the remaining exits lost **`-$244,370.77`**.
> 2. **Once fixed (zero lookahead, invariant-verified), `15m` TAMA loses money across every realistic scenario, every calendar year (`7/7`), every coin (`5/5`), both directions, and every single parameter combination (`0/25`).** Under Binance Mainnet VIP 0 friction (`2 bps` maker / `5 bps` taker + `2–3 bps` slip + real historical funding), uncompounded expectancy is **`-9.41 bps/trade` (`t = -5.97`, $p \approx 2.4 \times 10^{-9}$, Sharpe `-1.62`, PSR `0.0%`)**. A compounding `$1,000` account bleeds to **`$10.00` (`-99.0%`, MaxDD `99.5%`)**. Even `10,000`-path block bootstrap yields **`0.2%` probability of profit** and **`99.5%` probability of losing `>50%`**.
> 3. **The live Testnet profit (`$1,019.78 -> $6,765.22`, `+563.4%`) was `101.4%` accidental bug-amplified luck + 3 manual closes.** During a `-42.1%` BTC crash (`$81,753 -> $47,357`), stop-loss disarming plus **45 unintended pyramiding orders** drove exposure to **`43.04×` wallet leverage (`$36,783`)** in Epoch 1 and **`5.91×` (`$30,752`)** in Epoch 2. **13 manual/script flush orders generated `+$5,959.71`**, while all **147 autonomous bot closes lost `-$80.68` gross (`30.6%` WR, PF `0.960`) and `-$313.29` net of autonomous commissions**. Once patched (Epoch 3, Nov 21 – Dec 7), the bot **lost `-$299.07` (`-4.23%`)** in 16 days (`-$507` to `-$632` under Mainnet friction) even as BTC fell another **`-21.8%`**.
> 4. **The live production engine contains 23 verified engineering & math defects**, including an **active infinite phantom-exit loop firing every 180 seconds right now on Render** (`1,069` fake `ORDER_EXIT` events draining SQLite equity by `-$3,031.05`), a non-existent method call (`get_wallet_balance()`), silent stop-loss disarming (`91.7%` of Epoch 3 exits had their stop deleted beforehand), and fail-open API error handling (`[]` on `-1003` rate-limit bans).
> 5. **Constructive Quantitative Discovery — The Core CTA Idea Is NOT Garbage; The Timeframe Is.** Re-testing the *exact same* bug-free strategy across `15m` to `1d` reveals classic signal-to-cost scaling: fixed transaction costs (`~7–15 bps` RT) overwhelm `15m`'s `2.67 bps` gross edge, whereas **`4h` (`+59.2 bps/trade`, `t = +2.23`, Sharpe `+0.60`, PF `1.24`, `7/7` winning years, `25/25` parameter cells positive, `$1,000 -> $11,002` CAGR `+48.7%`)** and **`8h` (`+217.2 bps/trade`, `t = +2.54`, Sharpe `+0.86`, PF `1.66`)** exhibit realistic institutional CTA alpha (subject to multiple-testing DSR caveats and high drawdowns of `~44%`).

---

## §1. Smoking-Gun Proof: Why Every Prior Backtest Was Fake

### 1.1 The Mathematical Defect: Supertrend Flip Stop-Loss Inversion

In [tama_engine.py](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/tama_engine.py#L290-L303) and all four prior backtesters ([run_backtest_4yr.py](file:///F:/dr%20tanveer%20trdaing/15%20mint%20bot%20by%20glm%205.2%20btc,eth,sol,xrp,bnb%20572026/run_backtest_4yr.py#L298-L305), [high_friction_backtest.py](file:///F:/dr%20tanveer%20trdaing/15%20mint%20bot%20by%20glm%205.2%20btc,eth,sol,xrp,bnb%20572026/high_friction_backtest.py#L170-L177), [audit_lookahead_bias.py](file:///./scratch/audit/audit_lookahead_bias.py#L125-L148), and `run_hard_stress_backtest[_capped].py`), Supertrend stores a **piecewise-discontinuous** line:

$$
ST_t = \begin{cases}
\text{FLB}_t < C_t & \text{if } d_t = +1 \text{ (bullish)} \\
\text{FUB}_t > C_t & \text{if } d_t = -1 \text{ (bearish)}
\end{cases}
$$

When holding a **LONG** position (`side == 'LONG'`) and bar $i$ closes downward so Supertrend flips from $d_{i-1} = +1$ to $d_i = -1$, $ST_i$ **discontinuously jumps upward across the entire bar** from $\text{FLB}_{i-1}$ to $\text{FUB}_i = \frac{H_i + L_i}{2} + 2.5 \cdot \text{ATR}_i > C_i$. Every prior backtester executed:

```python
st_v = arr[s]['st'][i]               # 1) SAME-BAR lookahead (depends on close[i]!)
if side == 'LONG':
    pos['sl'] = max(pos['sl'], st_v) # 2) Sets LONG stop to final_upper[i] (+2.5 ATR ABOVE price!)
    if low[i] <= pos['sl']:          # 3) ALWAYS TRUE since low[i] <= close[i] < final_upper[i]!
        exit_price = pos['sl']       # 4) SELLS LONG ABOVE BAR HIGH on a crash bar!!
    elif st_dir[i] == -1:            # 5) DEAD CODE — literally NEVER executed!
        exit_price = close[i]
```

Symmetrically, on a **SHORT** position flipping from $d_{i-1} = -1$ to $d_i = +1$, `min(pos['sl'], st_v)` dropped the SHORT stop-loss to $\text{FLB}_i$ (**`2.5 × ATR` *below* the rally bar**), buying back losing shorts at massive phantom profits!

### 1.2 Empirical Verification on Prior Saved Trade Ledgers

| Prior Backtest / Artifact | Claimed Return / PF / WR | Total Trades | Exits via `Trend_Reversal` | Physically Impossible Exits (Outside `[low, high]`) | Fake PnL From Impossible Exits | PnL of Remaining Exits |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **6-Yr Audit** (`complete_6yr_trade_ledger.parquet`, Oct 2026) | `$50 -> $2.53M` / PF `2.46` / WR `54.7%` | `19,159` | **`0` (`0.00%`)** | **`8,521` (`44.48%`)** | **`+$2,769,844.12`** | **`-$244,370.77`** |
| **Original 4-Yr Audit** (`trades_4yr.csv`, BTC subset) | `$1k -> $2.15B` / Sharpe `8.46` / PF `2.05` | `3,804` | **`0` (`0.00%`)** | **`1,409` (`37.04%`)** | **`+$591,404,827.19`** | **`-$259,178,038.10`** |
| **Nov 21 Flash Uncapped** (`run_hard_stress_backtest.py`) | `$1k -> $1.58Q` / Sharpe `13.24` / WR `58.8%` | `11,988` | `0` | Same exact `st[i]` bug + **inverted & double-counted funding** | — | — |
| **Nov 21 Flash Capped** (`run_hard_stress_backtest_capped.py`) | `$10k -> $1.92M` / Sharpe `4.28` / WR `49.0%` | `12,785` | `0` | Same exact `st[i]` bug + **inverted & double-counted funding** | — | — |

**Per-Asset Impossible Fills in `complete_6yr_trade_ledger.parquet`:**
- `BTCUSDT`: `1,638 / 3,888` (`42.1%`) — Fake PnL `+$350,269.83` vs Valid `-$55,577.40`
- `ETHUSDT`: `1,730 / 3,963` (`43.7%`) — Fake PnL `+$486,456.45` vs Valid `-$11,777.74`
- `SOLUSDT`: `1,702 / 3,812` (`44.6%`) — Fake PnL `+$760,410.95` vs Valid `-$18,373.37`
- `BNBUSDT`: `1,781 / 3,724` (`47.8%`) — Fake PnL `+$541,384.48` vs Valid `-$50,056.21`
- `XRPUSDT`: `1,670 / 3,772` (`44.3%`) — Fake PnL `+$631,322.41` vs Valid `-$108,586.05`

**Concrete Example (also illustrated in Fig. 1 below):**  
- `LONG BTCUSDT` exit `2020-10-12 23:00 UTC`: Entry `$11,487.48`, bar range `[Low=$11,435.00, High=$11,661.18, Close=$11,567.10]` -> Prior audit exited as `"Trailing_SL"` at **`$11,667.64`** (`+0.06%` *above* the candle high, `+$68` above true causal stop `$11,600`!).
- `SHORT ETHUSDT` exit `2020-10-14 23:30 UTC`: Entry `$375.67`, bar range `[Low=$377.63, High=$379.67]` -> Prior audit exited at **`$375.16`** (`-0.65%` *below* the candle low!).

### 1.3 Additional Bugs in the Nov 21 Flash Backtester

1. **Inverted & Double-Counted Funding Fee:** The Flash model passed `funding_8h = -0.0001`, then executed `fund = notional * funding_8h; cash -= fund` (double negative -> **added free cash** every 8h!), and then **again** at exit executed `cash += (gross - exit_fee - pos['cum_funding'])` (adding the negative funding a **second** time!). Hence `Total Funding Cost: -$15,160.30` actually printed *negative cost = positive free money*.
2. **Lookahead in Adverse Selection Filter:** `sim_win = (c_bar > limit_p)` used bar `i`'s *future close* at fill time to decide whether bar `i`'s limit order got filled, without removing lookahead from intrabar stops.
3. **Wrong `MAX_NOTIONAL_CAP`:** Used `$50,000` despite `config.py` setting `$25,000` (`config.py:25`).
4. **Data Provenance Defect (Stitched Spot Data Inside `data_6yr`):** Spot-checking against live Binance Futures (`fapi.binance.com`) vs Spot (`api.binance.com`) proves that `data_6yr` is **NOT** pure Futures data as claimed:
   - `2021-05-19`: Futures (`+0.00 bps` vs `fapi`, `+9.11 bps` vs spot)
   - `2022-11-09`, `2023-06-15`, `2024-03-14`, `2025-02-03`, `2026-06-01`: **100.0% Binance SPOT** (`+0.00 bps` vs spot, up to **`8.77 bps` off from perpetual futures!**) — copied verbatim from `data_4yr` (`median |diff| = 0.00 bps` across all `140,155` bars).
   - `2026-09-15`, `2026-11-15`: Futures (`+0.00 bps` vs `fapi`).

![Buggy Supertrend Mirage vs Clean Causal Reality](./phd_fig1_buggy_vs_clean_equity.png)

---

## §2. Complete Source-Code & Mathematical Architecture Audit

### 2.1 Strategy Specification (Mathematical Truth vs Claims)

The strategy is a classic unhedged multi-asset **trend-following CTA** evaluated on 15-minute bar closes across `BTCUSDT`, `ETHUSDT`, `SOLUSDT`, `BNBUSDT`, and `XRPUSDT`:

- **Regime Alignment Filter:** $\text{EMA}_{50}(C_t) > \text{EMA}_{200}(C_t)$ and $C_t > \text{EMA}_{50}(C_t)$ for **LONG** (reversed for **SHORT**).
- **Trend Strength Gate:** $\text{ADX}_{14}(t) \ge 22.0$.  
  *Mathematical verification:* Despite seeding `atr[13]` on bars `0..13` vs `pdm_smooth[14]` on bars `1..14`, `atr * 14` cancels algebraically inside $DX_t = 100 \cdot \frac{|+DI_t - -DI_t|}{+DI_t + -DI_t}$. Empirical max deviation from canonical Wilder / TA-Lib `ADX(14)` after bar 100 is **`3.55 × 10⁻¹⁴`** (machine epsilon).
- **Trigger & Stop:** Supertrend with multiplier $m = 2.5$ — **claimed `Supertrend(10, 2.5)`, actually computes `Supertrend(14, 2.5)`** because `SUPERTREND_PERIOD = 10` is unused (`ATR(14)` vs `ATR(10)` median divergence: **`3.65%`**).
- **Initial Stop Distance:** $SL_0 = ST_t$, widened to $C_t \mp 1.5 \cdot \text{ATR}_{14}$ if $|C_t - ST_t| < 1.0 \cdot \text{ATR}_{14}$.
- **Entry Order:** Resting GTC limit staged at $P_{\text{lim}} = C_t \mp 0.1 \cdot \text{ATR}_{14}$ (1-bar / 15-min timeout).
- **Position Sizing:** Volatility-targeted risk $Q = \frac{0.02 \cdot W}{|P_{\text{lim}} - SL_0|}$, clamped to `0.65 × W` single-asset cap, `$25,000` notional cap, and `1.85 × W` aggregate headroom cap (`cooldown = 4 bars = 60 min`).

### 2.2 Master Catalog of Verified Bugs & Vulnerabilities (23 Defects)

#### Tier 1 — Critical (Financial Loss / Runaway Risk / Active Production Failure)

| # | Location | Defect | Proven Live / Backtest Impact |
| :-: | :--- | :--- | :--- |
| **C1** | [tama_engine.py:528, 543](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/tama_engine.py#L526-L555) | **Supertrend flip stop-loss inversion:** `pos['sl'] = max(pos['sl'], st_v)` (LONG) / `min` (SHORT) runs even when `st_dir` flips, setting stop *across* market price. | Triggers Binance **`API Error -2021: Order would immediately trigger`** (observed live at `2026-12-07 12:15:06 UTC` on XRPUSDT!) after `cancel_all_orders` already wiped the old SL; causes `44.5%` impossible fills in all prior backtests. |
| **C2** | [tama_engine.py:343-352, 429-435](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/tama_engine.py#L342-L352) | **Stop-loss disarming & infinite phantom-exit loop:** `on_tick_price` checks cumulative candle `low/high` against local `sl`, calls `cancel_all_orders(symbol)` (**deleting the real Binance stop-loss!**), then **skips** `place_market_order` because `if reason != 'Trailing_SL':`. | **ACTIVE RIGHT NOW** on Render every 180s! Disarmed **`91.7%` (`100/109`)** of Epoch 3 stops (leaving positions naked until candle close, e.g. `ETH -32.8 bps`, `SOL -47 bps`, `BTC -54 bps` worse). Logged **`1,069` duplicate fake `SYNC-*` exits (`-$3,031.05`)**, corrupting local equity from `$7,064.29` to `$4,036.42` (`-42.86%`). |
| **C3** | [tama_engine.py:629](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/tama_engine.py#L627-L633) | **Non-existent method `self.bridge.get_wallet_balance()`:** `BinanceTradeBridge` defines `get_balance()`, NOT `get_wallet_balance()`. | Throws `AttributeError` on **every single order**, silently caught, forcing sizing onto the corrupted SQLite balance (`$4,036` instead of `$6,765`), progressively shrinking order sizes toward dust. |
| **C4** | [binance_trade_bridge.py:204-206](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/binance_trade_bridge.py#L198-L211) | **Fail-open API error handling (`return []`):** On `-1003` IP ban or network timeout, `get_position_risk()` returns `[]` instead of raising. | Both `sync_live_exchange_positions()` and the anti-pyramiding lock treat `[]` as "zero open positions", wiping local tracking and **allowing pyramiding & leverage breaches** (`5.91×` in E2, `2.42×` in E3). |
| **C5** | [tama_engine.py:188, 764](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/tama_engine.py#L760-L765) | **Mainnet market data vs Testnet execution split:** Warmup REST & WebSocket read **Mainnet** (`fapi.binance.com`), while orders execute on **Testnet** (`testnet.binancefuture.com`). | Observed live spread up to **`+37.66 bps`** (XRP); historical fills up to **`373.8 bps` (`3.74%`)** outside Mainnet candle `[L, H]` (`74/1,454` fills = `5.1%`). Causes phantom fills, missed stops, and spurious taker crosses. |
| **C6** | [tama_engine.py:328-340, 705-716](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/tama_engine.py#L327-L341) | **Shadow fill simulation (no User Data Stream / order query):** Assumes a limit order filled purely because Mainnet cumulative candle `low/high` touched `limit_p` — even if Binance **rejected** `place_limit_order`, or if `low/high` happened *before* the order reached Binance. | Complete divergence between bot state and exchange state; no partial-fill handling; phantom stop placement on unfilled orders. |
| **C7** | [binance_trade_bridge.py:231-243](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/binance_trade_bridge.py#L231-L243) | **Missing `reduceOnly='true'` on market exit orders.** | If an exchange stop-loss already triggered milliseconds earlier, `Trend_Reversal` opens an **unintended opposite position**. **3 single-order sign flips** occurred live (`BTC` Nov 1, `XRP` & `ETH` Nov 4). |
| **C8** | [tama_engine.py:154-155](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/tama_engine.py#L151-L156) | **`sync_live_exchange_positions()` assigns `df['st'].iloc[-1]` without checking `st_dir` or price side.** | Syncing a LONG when `st_dir == -1` sets `init_sl > mark_price`, instantly firing the phantom `Trailing_SL` loop on the next tick. |

#### Tier 2 — Major (Execution Quality, Leverage Enforcement, State Integrity)

| # | Location | Defect | Impact |
| :-: | :--- | :--- | :--- |
| **M1** | [binance_trade_bridge.py:224](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/binance_trade_bridge.py#L220-L227) | **`timeInForce='GTC'` instead of `'GTX'` (Post-Only).** | **`20.9%` (`23/110`)** of Epoch 3 entry orders crossed the spread and paid taker fees. Overall blended volume was **`59.1%` Taker** (`59.6%` in E3). |
| **M2** | [tama_engine.py:495, 575, 616, 640](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/tama_engine.py#L570-L645) | **Synchronous REST burst inside WebSocket `on_message` thread:** Up to **4× redundant `GET /fapi/v2/positionRisk` calls per symbol** (20 signed calls in ~2s every 15m close!). | Blocks tick processing for `2–9s` at candle boundaries; triggers `-1003` IP bans on Render's shared egress IP (observed in logs). |
| **M3** | [tama_engine.py:640-651](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/tama_engine.py#L636-L651) | **Headroom ignores resting exchange open orders:** Only checks `positionRisk` + local `self.pending_orders`, ignoring uncancelled GTC orders on Binance. | Contributed to `E2` pyramiding (`BTC #28677871575` filled 47 min late) and `E3` `2.42×` breach (`$17,067` on `$7,064`, Nov 22). |
| **M4** | [tama_engine.py:508-509](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/tama_engine.py#L506-L510) | **300-bar sliding-window EMA(200) truncation:** Recomputes `ewm(span=200)` from scratch on last 300 bars (`(1 - 2/201)^300 = 4.98%` weight left on dropped bar 0; `8.21%` at `WARMUP_BARS=250`). | Measured on BTC (last 1,000 bars): **`P95 = 43.83 bps`**, **`max = 79.14 bps` (`$363.69`)** error; **flips `EMA50 > EMA200` regime filter on `4.20%` of all bars**. |
| **M5** | [tama_engine.py:187-206](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/tama_engine.py#L187-L206) | **Warmup includes unclosed live candle:** `klines` endpoint returns the in-progress candle as `row[-1]`; when it closes, it gets duplicated as an extra bar in `self.bars`. | Corrupts ATR/EMA/Supertrend on every restart. |
| **M6** | [config.py:45](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/config.py#L45), [tama_engine.py:271](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/tama_engine.py#L270-L272) | **Dead `SUPERTREND_PERIOD = 10` constant:** Code computes `ATR(14)` for Supertrend instead of `ATR(10)`. | `3.65%` median band-width mismatch vs specification. |
| **M7** | [tama_engine.py](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/tama_engine.py#L59-L60) | **Zero thread synchronization between WS loop and `_periodic_health_check`.** | Race conditions mutating `self.positions`, `self.pending_orders`, and `self.bars` simultaneously. |
| **M8** | [config.py:24](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/config.py#L24), [binance_trade_bridge.py:213-229](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/binance_trade_bridge.py#L213-L229) | **Hardcoded `MIN_NOTIONAL = 5.0` & no pre-flight filter validation.** | Real Binance Futures Mainnet minimums are **`$50` for BTCUSDT** and **`$20` for ETHUSDT** (verified live from `/fapi/v1/exchangeInfo`). Small-account BTC/ETH orders get rejected. |
| **M9** | [tama_engine.py:179-183](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/tama_engine.py#L178-L183) | **SQLite zombie open trades & missing `SYNC-*` inserts.** | Currently **`48` zombie `'OPEN'` rows** in Render SQLite (actual open on Binance: `1` SOLUSDT). |
| **M10** | [binance_trade_bridge.py](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/binance_trade_bridge.py#L21-L40) | **Exchange leverage & margin mode never configured.** | All positions default to **`10× cross margin`** instead of isolated / bounded margin. |

#### Tier 3 — Security, Infrastructure & Telemetry Defects

| # | Location | Defect |
| :-: | :--- | :--- |
| **S1** | [config.py:75-76](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/config.py#L75-L76) | **Hardcoded API key & secret committed in Git** (`medicosese/2027bot`). Even for Testnet, secrets must never be hardcoded in source control. |
| **S2** | [server.py:24-164](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/server.py#L24-L164) | **Unauthenticated public endpoints** (`/`, `/logs`, `/trades_data` = `3.5 MB` DB dump!) with `Access-Control-Allow-Origin: *`, single-threaded `HTTPServer`, and instantiating a brand-new `StateManager()` (useless lock) on every request. |
| **S3** | [render.yaml:7](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/render.yaml#L1-L21) | **Render `plan: free` ephemeral filesystem & idle spin-down:** Wipes SQLite DB + logs on every redeploy/restart; shared egress IP drives Binance `-1003` bans. |
| **S4** | [binance_trade_bridge.py:99-111](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/binance_trade_bridge.py#L99-L111) | **`code == 200` logged as `ERROR`:** Binance `DELETE /allOpenOrders` returns `{"code": 200, "msg": "..."}` on success; bridge treats any `'code'` key as an API error. |
| **S5** | [tama_engine.py:28](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/tama_engine.py#L27-L36), [state_manager.py:115, 271](file:///F:/dr%20tanveer%20trdaing/tama_live_bot/state_manager.py#L271-L276) | **No log rotation** (single log grows indefinitely); `sync_capital_state` overwrites `initial_balance` on restart; `get_summary_stats()` reads stale `events` instead of `account_snapshots`; `cum_funding` is never tracked in live mode. |

---

## §3. Independent 6.16-Year Zero-Lookahead Stress Backtests

An independent backtest engine was written from scratch and **verified bit-for-bit across two separate implementations** (pure-Python `phd_backtest_suite.py` and Numba `@njit` `phd_backtest_numba.py`, `0` invariant violations, cash reconciliation `< $10^{-4}`). Every unslipped entry and exit price is asserted inside `[low[i], high[i]]`. Funding uses **real historical Binance Futures rates** with verified sign ($\Delta\text{cash}_{\text{LONG}} = -V_t r_t$, $\Delta\text{cash}_{\text{SHORT}} = +V_t r_t$).

### 3.1 Uncompounded Expectancy (`$1,000` Fixed Notional / Trade, 2020-10-09 → 2026-12-07)

Removing compounding isolates pure per-trade edge, $t$-statistics, Lo (2002) autocorrelation-adjusted Sharpe (`SR_Lo`), and Bailey & López de Prado (2012) Probabilistic Sharpe Ratio (`PSR`):

| Scenario | Trades | Fill % | Win Rate | PF | Payoff | Gross (bps) | Net (bps) | $t$-stat | Net PnL (`$`) | Sharpe | `SR_Lo` | PSR | Impossible Fills |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| *BUGGY (Prior Logic, Zero Fric)* | `19,754` | `86.1%` | `58.6%` | `2.93` | `2.07×` | `+66.32` | `+66.32` | `+37.85` | `+$131,003` | `+10.81` | `+9.02` | `100.0%` | **`8,774`** |
| *BUGGY (Prior Logic, VIP0+RealF)* | `19,754` | `86.1%` | `54.4%` | `2.44` | `2.05×` | `+63.30` | `+55.90` | `+32.00` | `+$110,420` | `+9.14` | `+7.65` | `100.0%` | **`8,774`** |
| **CLEAN: Zero Friction (GTC 0.1 ATR)** | `19,426` | `86.2%` | `31.8%` | `1.02` | `2.18×` | `+1.02` | `+1.02` | `+0.64` | `+$1,973` | `+0.18` | `+0.19` | `67.1%` | `0` |
| **CLEAN: Zero Friction (Market Open)** | `19,456` | `100.0%` | `32.4%` | `1.04` | `2.17×` | `+2.67` | `+2.67` | `+1.67` | `+$5,188` | `+0.46` | `+0.50` | `87.8%` | `0` |
| **CLEAN: Zero Friction `ST(10,2.5)` Mkt** | `19,040` | `100.0%` | `32.2%` | `1.06` | `2.23×` | `+3.42` | `+3.42` | `+2.07` | `+$6,516` | `+0.56` | `+0.61` | `92.3%` | `0` |
| **CLEAN: Testnet Fees (`2/4bps`, 0 slip)** | `19,426` | `86.2%` | `30.0%` | `0.92` | `2.14×` | `+1.02` | **`-5.38`** | **`-3.41`** | **`-$10,453`** | **`-0.93`** | `-1.02` | `1.3%` | `0` |
| **CLEAN: Mainnet VIP0 GTC (`2/5+2/3bp`)** | `19,426` | `86.2%` | **`29.0%`** | **`0.86`** | `2.11×` | `-2.01` | **`-9.41`** | **`-5.97`** | **`-$18,285`** | **`-1.62`** | `-1.77` | **`0.0%`** | `0` |
| **CLEAN: VIP0 GTX + `0.05 ATR` pen** | `19,396` | `80.3%` | `28.5%` | `0.83` | `2.08×` | `-4.33` | **`-11.70`** | **`-7.43`** | **`-$22,695`** | **`-2.03`** | `-2.22` | `0.0%` | `0` |
| **CLEAN: VIP0 GTX + `0.15 ATR` pen** | `19,345` | `70.3%` | `27.5%` | `0.77` | `2.03×` | `-8.99` | **`-16.36`** | **`-10.44`** | **`-$31,657`** | **`-2.87`** | `-3.13` | `0.0%` | `0` |
| **CLEAN: Mainnet VIP0 Market (`5+2/3bp`)** | `19,456` | `100.0%` | `28.4%` | `0.82` | `2.07×` | `-2.34` | **`-12.71`** | **`-7.99`** | **`-$24,736`** | **`-2.17`** | `-2.36` | `0.0%` | `0` |
| **CLEAN: Harsh Stress (`5/5+5/8bp+pen`)** | `19,411` | `81.5%` | `26.5%` | `0.73` | `2.04×` | `-9.34` | **`-19.91`** | **`-12.64`** | **`-$38,645`** | **`-3.44`** | `-3.73` | `0.0%` | `0` |
| **CLEAN: True `ST(10,2.5)` VIP0 GTC** | `19,013` | `86.2%` | `28.6%` | `0.87` | `2.18×` | `-1.26` | **`-8.68`** | **`-5.32`** | **`-$16,500`** | **`-1.42`** | `-1.57` | `0.0%` | `0` |

**Key Microstructure Takeaways:**
- **Exact Breakeven Round-Trip Cost (`15m`):** **`2.67 bps` TOTAL round-trip** (`1.33 bps` per side)! At `4 bps` RT it is already `-1.33 bps` (`-$2,596`); at `10 bps` RT it is `-7.34 bps` (`-$14,271`).
- **Empirical Proof of Adverse Selection:** Even at **zero fees**, placing a passive `0.1 ATR` limit pullback lowers gross expectancy from **`+2.67 bps` to `+1.02 bps` (`-1.65 bps` lost!)** because the `13.8%` of unfilled signals are runaway breakout winners. Adding realistic `0.05`–`0.15 ATR` queue penetration destroys expectancy further from **`-9.41 bps` → `-16.36 bps`**.
- **Model-to-Live Validation:** Our clean `15m` win rate (**`29.0%–31.8%`**) directly matches the bot's actual autonomous live Testnet win rate (**`30.6%`** across 147 closes; `32.7%` in E1; `33.9%` in E3; `28.2%` in SQLite), proving our clean engine faithfully captures live dynamics while the prior `49%–58%` WR backtests did not.

### 3.2 Compounding Real Account (`$1,000` Start, `2%` Risk, `1.85×` Headroom, `0.65×` Single Cap)

| Scenario | Start | Final Equity | Total ROI | CAGR | Max DD | Trades | Fees Paid | Real Funding CF | Sharpe |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| *BUGGY (Prior Logic, VIP0)* | `$1,000` | `$2,585,476.71` | `+258,448%` | `+258.5%` | `16.1%` | `19,731` | `$333,418` | `-$15,295` | `+3.93` |
| **CLEAN: Zero Friction (GTC)** | `$1,000` | `$2,183.01` | `+118.3%` | `+13.5%` | `85.4%` | `18,485` | `$0` | `$0` | `+0.55` |
| **CLEAN: Zero Friction (Market)** | `$1,000` | `$15,304.73` | `+1,430.5%` | `+55.8%` | `70.6%` | `18,702` | `$0` | `$0` | `+0.93` |
| **CLEAN: Testnet Fees (`2/4`, 0 slip)** | `$1,000` | **`$9.98`** | **`-99.0%`** | `-52.7%` | **`99.7%`** | `13,750` | `$2,949` | `-$240` | `-0.57` |
| **CLEAN: Mainnet VIP0 GTC** | `$1,000` | **`$10.00`** | **`-99.0%`** | `-52.7%` | **`99.5%`** | `8,521` | `$1,801` | `-$169` | `-0.77` |
| **CLEAN: Mainnet VIP0 Market** | `$1,000` | **`$9.98`** | **`-99.0%`** | `-52.7%` | **`99.4%`** | `7,573` | `$2,188` | `-$173` | `-0.78` |
| **CLEAN: Harsh Stress** | `$1,000` | **`$9.83`** | **`-99.0%`** | `-52.8%` | **`99.1%`** | `4,977` | `$843` | `-$49` | `-0.98` |
| **CLEAN: Old `2.88×` Cap VIP0** | `$1,000` | **`$9.89`** | **`-99.0%`** | `-52.8%` | **`99.7%`** | `5,730` | `$3,367` | `-$363` | `-0.34` |
| **CLEAN: `$50` Start (Old Audit)** | `$50` | **`$9.92`** | **`-80.2%`** | `-23.1%` | `85.8%` | `3,970` | `$58` | `-$7` | `-0.21` |
| **CLEAN: `$500` Canary VIP0 GTC** | `$500` | **`$9.81`** | **`-98.0%`** | `-47.2%` | `99.1%` | `7,948` | `$981` | `-$91` | `-0.62` |
| *Benchmark: BTC Buy & Hold (1×)* | `$1,000` | `$4,165` | `+316.1%` | `+26.0%` | `76.7%` | `1` | `$0` | `$0` | `+0.70` |

*(Note: Compounding halts at the `$10` minimum-balance guard — without it, accounts approach `$0.00`.)*

### 3.3 Year-by-Year, Per-Asset & Directional Decomposition (`15m` Clean VIP0 GTC, `$1k` Fixed)

- **7 / 7 Calendar Years Negative:** `2020 Q4`: `-$709.8` (`-10.0 bps`) | `2021`: `-$1,090.3` (`-3.6 bps`) | `2022`: `-$3,978.6` (`-12.5 bps`) | `2023`: `-$3,780.8` (`-12.0 bps`) | `2024`: `-$4,651.7` (`-14.6 bps`) | `2025`: `-$2,465.3` (`-7.7 bps`) | `2026 YTD`: `-$1,608.4` (`-5.4 bps`).
- **5 / 5 Assets Negative:** `ETHUSDT` `-$2,590.0` (`-6.5 bps`) | `BNBUSDT` `-$2,635.1` (`-7.0 bps`) | `SOLUSDT` `-$3,889.3` (`-10.0 bps`) | `BTCUSDT` `-$4,548.3` (`-11.5 bps`) | `XRPUSDT` `-$4,622.2` (`-12.2 bps`).
- **Both Sides Negative:** `LONG` (`9,653` tr): `-$6,610.3` (`-6.85 bps`, PF `0.90`, funding `-$775.7`) | `SHORT` (`9,773` tr): `-$11,674.6` (`-11.95 bps`, PF `0.83`, funding `+$46.6`).
- **Fixed-R Take-Profits Do NOT Save `15m`:** Testing `TP = 2R, 3R, 4R, 6R` yields `-$19,749`, `-$16,089`, `-$15,196`, and `-$14,583` (`SR = -1.85` to `-1.25`).

### 3.4 CAPM Beta Smile & 10,000-Path Stationary Block Bootstrap ($b = 10$ days)

- **BTC CAPM Regression (`15m` VIP0 GTC):** `alpha = -47.03%/yr`, `beta = -0.1354`, `corr = -0.1144`, **`up-beta = +0.3091`**, **`down-beta = -0.8786`**. This is the exact signature of a **long-gamma CTA straddle** (makes money during violent trends in *either* direction, especially down), completely buried beneath `-47%/yr` in transaction-cost theta decay.
- **10,000-Path Block Bootstrap (`$1,000` start, 6.16 yrs):**
  - `15m VIP0 GTC`: **`P(Profit) = 0.2%`**, **`P(Lose >50%) = 99.5%`**, **`P(Lose >90%) = 93.5%`**, Median Final Equity = **`$10.31`** (`[P5=$1, P95=$123]`), Median MaxDD = **`99.3%`** (`P95 = 99.9%`).
  - `4h VIP0 GTC`: **`P(Profit) = 95.5%`**, **`P(Lose >50%) = 1.3%`**, **`P(Lose >90%) = 0.0%`**, Median Final Equity = **`$8,741.41`** (`[P5=$1,074, P95=$78,886]`), Median MaxDD = **`57.6%`** (`P95 = 79.1%`).

---

## §4. Full Live Testnet Forensic Audit (Oct 20 – Dec 7, 2026)

### 4.1 Exact Exchange Ground-Truth Reconciliation (`$0.0000` Discrepancy)

| Reconciliation Line Item | Amount (USDT) | Source |
| :--- | :---: | :--- |
| Verified Starting Balance (`2026-10-20 00:00 UTC`) | `$1,019.7846` | Preceded by pre-Oct 20 `NEARUSDT` cleanup |
| `+` Total Realized Trading PnL (`2026-10-20` → `12-07`) | `+$5,879.0293` | Paginated `/fapi/v1/income` (`REALIZED_PNL`) |
| `−` Total Exchange Commissions (`1,454` fills, `$816,968` vol) | `-$259.9410` | Blended **`3.18 bps`** (`40.9%` Maker / **`59.1%` Taker**) |
| `+` Total Testnet Funding Received (`+138.50 / -12.16`) | `+$126.3453` | Real Mainnet equiv: **`+$61.16`** (**`+$65.18` mirage!**) |
| **`=` Verified Binance Wallet Balance (`2026-12-07 12:18 UTC`)** | **`$6,765.2182`** | **Discrepancy: `$0.0000`** |
| Open Position (`SOLUSDT LONG 0.14 @ $62.70`, mark `$61.81`) | `-$0.1246` uPnL | Notional `$8.65`, Algo SL `SELL @ $61.70` |

### 4.2 Epoch-by-Epoch Breakdown & Comparison vs Bug-Free Simulation

During Oct 20 – Dec 7, the entire crypto market suffered a **massive sustained crash**: `BTC -42.1%` (`$81,753 -> $47,357`), `SOL -41.0%`, `XRP -38.9%`, `ETH -38.6%`, `BNB -37.6%`.

| Epoch | Window | Fills (Orders) | Volume | Taker % | Peak Notional | Peak Leverage (Wallet / Est Eq) | Realized PnL | Comm | Funding | **Actual Testnet Net** | **Bug-Free Clean `15m` VIP0 Sim** |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **E1a** | Oct 20 – Nov 13 (Unpatched auto) | `568 (100)` | `$155,491` | `52.4%` | `$36,783` | **`43.04× / 14.39×`** | `-$209.18` | `-$47.39` | `+$91.48` | **`-$165.09`** | `-$5.39` (`-0.53%`) |
| **E1b** | Nov 13 03:46 (Script Flush #1) | `5 (4)` | `$35,744` | `100.0%` | — | — | **`+$4,365.11`** | `-$14.30` | `$0.00` | **`+$4,350.81`** | *(combined above)* |
| **E2a** | Nov 13 – Nov 21 (Patch v1 + Nov 17 manual) | `114 (29)` | `$99,032` | `48.1%` | `$30,752` | **`5.91× / 5.73×`** | `+$1,748.67`* | `-$29.33` | `+$23.16` | **`+$1,742.50`** | `-$513.56` (`-9.87%`) |
| **E2b** | Nov 21 13:33 (Script Flush #2) | `5 (5)` | `$9,890` | `100.0%` | — | — | **`+$120.23`** | `-$3.96` | `$0.00` | **`+$116.28`** | *(combined above)* |
| **E3** | **Nov 21 – Dec 7 (Fully Patched v2)** | `762 (219)` | **`$516,811`** | **`59.6%`** | `$17,067` | **`2.42× / 2.42×`** | **`-$145.80`** | **`-$164.96`** | `+$11.70` | **`-$299.07` (`-4.23%`)** | **`-$242.38` (`-3.43%`)** |

*\*Of `E2a`'s `+$1,748.67`, **`+$1,474.37`** came from the user's manual close at `Nov 17 17:11 UTC` (on positions that had STILL pyramided to `14.80 BNB = $9,131.60` and `77.93 SOL` despite the Nov 13 "patch"!). Only `+$274.30` came from 4 autonomous closes.*

- **Manual / Script Flushes (`13` closing orders):** **`+$5,959.71`** (**`101.4%`** of all realized trading PnL).
- **Autonomous Bot Closes (`147` closing orders):** **`-$80.68` GROSS** (`45/147 = 30.6%` WR, Gross Profit `+$1,929.88`, Gross Loss `-$2,010.57`, Gross PF **`0.960`**). Net of autonomous commissions (`-$232.61`), autonomous trading lost **`-$313.29`**.
- **If Bug-Free `15m` TAMA Had Run Oct 20 – Dec 7 (`$1,019.78` start):** It would have **LOST `-10.75%` (`$910.16`)** under Mainnet VIP 0 GTC (`-13.31%` Market, `-30.94%` Harsh Stress)!

### 4.3 Realistic Mainnet Friction Replay on Epoch 3 (Nov 21 – Dec 7, `$516,811` Volume)

| Replay Assumption (Epoch 3: `109` closing orders, `33.9%` WR, Gross PF `0.912`) | Fees | Extra Slippage | Funding | Net PnL (`$`) | 16-Day ROI |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Actual Testnet Observed | `-$164.96` | `$0.00` | `+$11.70` | **`-$299.07`** | `-4.23%` |
| Mainnet VIP 0 (`2/5 bps`) + True Mainnet Funding | `-$195.76` | `$0.00` | **`-$0.18`** | **`-$341.74`** | `-4.84%` |
| Mainnet VIP 0 + `3 bps` Taker Slip + Zero Funding | `-$195.76` | `-$92.40` | `$0.00` | **`-$433.97`** | `-6.14%` |
| Mainnet VIP 0 + `5 bps` Taker Slip + Flipped Funding | `-$195.76` | `-$154.00` | `-$11.70` | **`-$507.27`** | `-7.18%` |
| Mainnet VIP 0 + `8 bps` Taker Slip + `1 bp` Maker + Adverse Funding | `-$195.76` | `-$267.28` | `-$23.40` | **`-$632.25`** | `-8.95%` |

> [!NOTE]
> **Two-Sided Fairness Adjustment (Testnet Thin-Book Flash Wicks):** Comparing all `1,454` live Testnet fills against simultaneous Mainnet 15m `[low, high]` bars reveals `3` massive fake Testnet liquidity wicks during Epoch 3 (`BTC` Nov 23 `262 bps` below Mainnet low = `-$106.92`; `SOL` Dec 7 `374 bps` below = `-$93.45`; `ETH` Dec 5 `287 bps` above = `-$61.38`; total Epoch 3 distortion `-$269.30`). Even if we **generously credit back all `+$269.30`**, Epoch 3 still loses **`-$29.77`** on Testnet — and **`-$165` to `-$238` NET LOSS** under realistic Mainnet VIP 0 fees, `3–5 bps` slippage, and true `-$0.18` funding!

### 4.4 Funding Rate Mirage: Exact Measurement vs Real Mainnet

Replaying the exact timestamped live position quantities across every real Binance Mainnet 8h/4h funding timestamp (`Oct 20 – Dec 7`):
- **Total Testnet Funding Paid to Account:** **`+$126.35`**
- **True Binance Mainnet Funding Equivalent:** **`+$61.16`** (**Testnet overstated funding by `+$65.18` = `+106.6%`!**)
  - Epoch 1: Testnet `+$91.48` vs True Mainnet `+$59.89` (`+$31.59` mirage)
  - Epoch 2: Testnet `+$23.16` vs True Mainnet `+$1.45` (`+$21.71` mirage)
  - Epoch 3: Testnet `+$11.70` vs True Mainnet **`-$0.18`** (`+$11.88` mirage)

*(Nuance check: Mainnet funding stayed slightly positive on average (`+0.22` to `+0.55 bps/8h`) due to Binance's `+1 bp` baseline interest term, dipping negative on `8–30` intervals down to `-2.02 bps` on SOL — so funding was half as generous as Testnet, not deeply negative in E1, while turning slightly negative in E3.)*

![Live Testnet Forensic Trajectory and Waterfall](./phd_fig2_live_forensic_decomposition.png)

---

## §5. Constructive Discovery: Multi-Timeframe Scaling & Parameter Stability

Trend-following expectancy scales roughly with trade volatility ($\propto \sqrt{\Delta t}$), whereas exchange fees and slippage are **fixed per trade** (~`7–15 bps` round-trip). Resampling the exact same 6.16-year dataset cleanly across 7 timeframes (`$1,000` fixed notional, real funding, zero parameter optimization):

| Timeframe | Mode | Trades | Win Rate | PF | Payoff | Gross (bps) | Net (bps) | $t$-stat | Net PnL | Fees | Real Funding | Sharpe | `SR_Lo` | PSR | DSR (`21` trials) |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`15m`** | VIP0 GTC | `19,426` | `29.0%` | `0.86` | `2.11×` | `-2.0` | **`-9.4`** | `-5.97` | `-$18,285` | `$13,660` | `-$729` | **`-1.62`** | `-1.77` | `0.0%` | `0.0%` |
| **`30m`** | VIP0 GTC | `9,901` | `30.5%` | `0.95` | `2.16×` | `+3.0` | **`-5.0`** | `-1.48` | `-$4,924` | `$6,950` | `-$938` | **`-0.42`** | `-0.45` | `15.7%` | `0.2%` |
| **`1h`** | VIP0 GTC | `5,009` | `30.9%` | `1.02` | `2.29×` | `+12.1` | `+2.7` | `+0.42` | `+$1,359` | `$3,511` | `-$1,175` | `+0.11` | `+0.12` | `61.0%` | `4.9%` |
| **`2h`** | VIP0 GTC | `2,549` | `32.5%` | `1.08` | `2.24×` | `+26.9` | `+14.0` | `+1.07` | `+$3,575` | `$1,787` | `-$1,489` | `+0.29` | `+0.33` | `76.9%` | `11.2%` |
| **`4h`** | VIP0 GTC | `1,251` | **`35.7%`** | **`1.24`** | `2.23×` | `+79.3` | **`+59.2`** | **`+2.23`** | **`+$7,407`** | `$880` | `-$1,628` | **`+0.60`** | **`+0.65`** | **`93.2%`** | `32.7%` |
| **`4h`** | VIP0 Mkt | `1,252` | `35.9%` | `1.23` | `2.18×` | `+79.2` | `+56.4` | `+2.09` | `+$7,056` | `$1,257` | `-$1,604` | `+0.57` | `+0.61` | `92.0%` | `29.5%` |
| **`8h`** | VIP0 GTC | `600` | **`37.0%`** | **`1.66`** | `2.82×` | `+256.0` | **`+217.2`** | **`+2.54`** | **`+$13,034`** | `$425` | `-$1,904` | **`+0.86`** | **`+0.96`** | **`98.7%`** | `57.5%` |
| **`1d`** | VIP0 GTC | `195` | `33.8%` | `1.43` | `2.80×` | `+304.5` | `+255.7` | `+1.11` | `+$4,987` | `$139` | `-$813` | `+0.47` | `+0.45` | `86.6%` | `21.1%` |

- **Compounding `$1,000` (VIP0 GTC + real funding, 6.16 yrs):**
  - `15m`: **`$10.00` (`-99.0%`, MaxDD `99.5%`)**
  - `1h`: **`$632.43` (`-36.8%`, MaxDD `90.2%`)**
  - **`4h`**: **`$11,002.13` (`+1,000.2%`, CAGR `+48.7%`, MaxDD `44.2%`, Sharpe `+0.98`)** — Market orders: **`$8,674.44` (`+767.4%`, MaxDD `43.4%`)**
  - `1d`: `$1,482.29` (`+48.2%`, CAGR `+7.3%`, MaxDD `37.3%`)
- **`4h` Yearly Consistency (`7 / 7` calendar years positive, `warmup=210`):** `2020`: `+$504.5` | `2021`: `+$1,291.3` | `2022`: `+$802.2` | `2023`: `+$2,079.4` | `2024`: `+$986.5` | `2025`: `+$1,131.2` | `2026 YTD`: `+$710.1` (**Live OOS Oct 20–Dec 7: `+$656.0` on 39 trades**!).
- **Honest PhD Caveats on `4h` / `8h`:**
  1. **Directional Asymmetry:** On `4h`, `LONG` made `+$7,630.8` (`633` tr) while `SHORT` was flat at **`-$125.7`** (`621` tr, serving as a bear-market tail hedge during 2022 and late 2026). On `8h`, `LONG` = `+$10,780.2`, `SHORT` = `+$1,995.3`, with `54%` of profit earned in `2021`.
  2. **Multiple-Testing Discipline (`DSR`):** After penalizing for `21` tested timeframe×mode trials, Deflated Sharpe Ratio is `32.7%` (`4h`) and `57.5%` (`8h`) — below the strict `95%` statistical threshold. Treat `4h`/`8h` as a **strong structural hypothesis** requiring re-verification on pure un-stitched Futures data and forward out-of-sample testing, NOT a guaranteed profit machine.
  3. **Funding Becomes the #1 Cost:** On `4h`, real funding (`-$1,628`) is nearly **2× trading fees (`-$880`)** — meaning carry-aware filters (avoiding extreme positive funding longs) are a natural next research lever.
  4. **Realistic Drawdowns:** Expect `40%–60%` drawdowns at `2%` risk/trade (`P95 = 79.1%` in block bootstrap). Institutional desks cut risk per trade to `0.5%–1.0%` or target `15%–20%` annualized volatility.

![Multi-Timeframe Alpha Scaling and Annual 15m Breakdown](./phd_fig3_timeframe_and_cost_scaling.png)

![Parameter Surface Heatmaps Across 15m 1h 4h](./phd_fig4_parameter_heatmaps.png)

---

## §6. Actionable Engineering & Quant Roadmap

1. **Immediate (Today):** Keep **zero real money** on this bot. Optionally halt the Render service or stop the live `15m` infinite phantom-exit loop (and close the `0.14 SOL` `$8.65` residual position on Testnet).
2. **Engine Rewrite (Mandatory Before *Any* Mainnet Canary):**
   - Fix Supertrend trailing stop to update **only** when `st_dir == position_side` using `flb` / `fub`, strictly checking `sl < mark` (LONG) and `sl > mark` (SHORT).
   - **Delete synthetic tick fills & tick stop-cancels (`on_tick_price`).** Replace with Binance Futures **User Data Stream** (`ORDER_TRADE_UPDATE` / `ACCOUNT_UPDATE` WebSocket) + periodic REST reconciliation with explicit exception propagation (**never fail-open `return []`**!).
   - Fix `get_wallet_balance()` → `get_balance()` (prefer `totalMarginBalance` or `availableBalance`), add `reduceOnly='true'` on all exit orders, switch entries to **Market** (or true `GTX` post-only with fill confirmation — on `4h`, market entries give `96%` of GTC edge with zero adverse-selection misses!).
   - Match data feed venue to execution venue (`testnet` WS for Testnet, `mainnet` WS for Mainnet); enforce exchange-specific `minNotional`/`stepSize`/`tickSize`; set explicit leverage & margin type on startup; keep `>=1,000` warmup bars (or maintain recursive O(1) incremental EMA state with zero truncation drift) and drop the unclosed candle from `fetch_warmup_candles`.
   - Move off ephemeral Render free tier (use persistent volume / PostgreSQL + dedicated static IP VPS, authenticated telemetry endpoints, rotating logs, and rotate/remove hardcoded API keys from Git).
3. **Strategy Upgrade (Research Before Live):**
   - Migrate from **`15m`** (dead zone, `0/25` cells positive) to **`4h`–`8h`** (or ensemble `4h + 8h` volatility-targeted CTA, `0.5%–1.0%` risk/trade).
   - Re-download **100% pure Binance USDT-M Futures** klines (2020–2026, eliminating the stitched spot segment) and run purged K-fold / anchored walk-forward validation + funding-rate carry filter + correlation-adjusted portfolio risk budgeting (vol targeting / inverse-correlation weighting).
   - Only after the clean engine passes **30 days of zero-discrepancy Testnet execution** (`0` phantom exits, `0` `-2021` errors, `0` leverage breaches), run a small **`$300–$500` Mainnet canary** at `0.5%–1.0%` risk per trade.

---

## §7. Reproducibility Scripts & Raw Data Assets

All independent audit scripts and extracted raw datasets are persisted in `scratch/`:
- Live exchange fetcher: [fetch_live_audit.py](file:///./scratch/fetch_live_audit.py)
- Prior backtest impossible-fill verifier: [verify_prior_backtests.py](file:///./scratch/verify_prior_backtests.py)
- Live ledger & Render DB reconciler: [analyze_live_full.py](file:///./scratch/analyze_live_full.py) & [forensic_deep_dive_live.py](file:///./scratch/forensic_deep_dive_live.py)
- Live Testnet-vs-Mainnet fill & real funding replay: [replay_live_on_mainnet.py](file:///./scratch/replay_live_on_mainnet.py) & [check_outside_fills_detail.py](file:///./scratch/check_outside_fills_detail.py)
- Independent zero-lookahead 6.16-yr backtest engines (cross-verified): [phd_backtest_suite.py](file:///./scratch/phd_backtest_suite.py) & [phd_backtest_numba.py](file:///./scratch/phd_backtest_numba.py)
- `4h`/`8h` yearly & OOS validation: [check_4h_8h_yearly.py](file:///./scratch/check_4h_8h_yearly.py)
- Summary JSON: [phd_summary.json](file:///./scratch/phd_results/phd_summary.json)
- Charts generator: [generate_phd_charts.py](file:///./scratch/generate_phd_charts.py)
