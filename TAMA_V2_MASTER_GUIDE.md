# TAMA v2 — Master Architecture, Operations & Handover Guide

> **Audience:** Operators, quant teammates, and any future frontier AI agent inspecting this repository.  
> **Status:** Production `2.0.0-B_AllWeather` · Deployed on Binance USDT-M Futures Testnet (`Stage 0: 60-Day Operational Gate`)  
> **Launch Baseline Record:** [`BASELINE_STAGE0_TESTNET.json`](./BASELINE_STAGE0_TESTNET.json)  
> **Verified Research Archive:** [`docs/TAMA_V2_ALPHA_RESEARCH_BLUEPRINT.md`](./docs/TAMA_V2_ALPHA_RESEARCH_BLUEPRINT.md) · [`docs/TAMA_PHD_FORENSIC_AUDIT_DEC2026.md`](./docs/TAMA_PHD_FORENSIC_AUDIT_DEC2026.md)

---

## 1. How We Got Here (Zero-Illusion History)

1. **Forensic Audit of TAMA v1 (Dec 7, 2026):** TAMA v1 (`15m` Supertrend + EMA50/200 + ADX22 on 5 coins) showed fake multimillion-dollar backtests caused by a same-bar Supertrend stop-inversion bug (`44.48%` of exits occurred outside candle `[low, high]`, fabricating `+$2.77M`) plus stitched spot data and double-counted negative funding in old Flash-model stress scripts. Bug-free TAMA v1 lost `-9.41 bps/trade` (`SR = -1.62`, `t = -5.97`, `0/25` parameters positive, `7/7` losing years). Its Testnet demo gain (`$1,019.78 → $6,765.09`) came `101.4%` from 3 manual closes following 45 unintended pyramiding orders while 147 autonomous closes lost `-$313.29` net. All v1 code and legacy Flash files were removed from this repository so future agents see zero hallucinated artifacts.
2. **3-Round Zero-Lookahead Research (`120` Trials, Dec 7, 2026):** Built on `1,216,322` pure, un-stitched Binance USDT-M Futures `1h` bars + `152,123` real historical funding settlements (`24` survivorship-conscious coins, `2020-10 → 2026-12`, `0` gaps) with strict chronological isolation (`IS: 2021–2024H1`, `OOS-1: 2024H2–2025`, `BLIND LOCKBOX: 2026-01 → 2026-12-07`).
3. **One-Shot Blind `2026` Validation (`B_AllWeather`, `8h`, Full `8.0 bp/side = 16 bp RT` Taker):**
   - **Blind `2026` Lockbox** *(while BTC plunged `-45.4%`)*: **`SR = +2.43`** (`Lo +2.58`, **`+38.1%`**, `6.2%` MDD unlevered; `+13.2%` during the Oct 20–Dec 7 `-41.6%` BTC crash!).
   - **Full 6-Year (`2021–2026`):** **`SR = +2.44`** (`t = 5.95`, `6/6` winning years, `55/72 = 76.4%` winning months with `VT18`, `25/25` parameter stability cells positive).
   - **Realistic Ex-2021 (`2022–2026`):** **`SR = +1.94`**.
   - **Forensic Checks:** `0.000e+00` prefix-invariance lookahead error, `2.78e-17` NumPy accounting agreement, random placebo mean `SR = -0.20`, survives zero funding (`+1.48` ex-21), dropping `BNB+SOL+TRX` simultaneously (`+1.23`), size-neutralization (`+1.75`), `+24h` execution delay (`+1.87` blind 2026), and `-80%/yr` synthetic rugs (`+1.78`).
4. **Independent Peer Review & Consensus Settings (Dec 8, 2026):** Audited DeepSeek's staged rollout feedback empirically on `1h` data — confirming 60d operational gating and pre-committed scheduled capital additions, while proving **CROSS Margin** (in a dedicated wallet) is mandatory over Isolated Margin (`Isolated 5×` caused `222` single-coin liquidations turning `$100 → $45.49`, while `CROSS 5×` had `0` liquidations and turned `$100 → $60,111`), **GTX Maker-First → IOC** beats Taker-only even at `$20` (`$0.24/mo` vs `$0.55/mo` fees; `2.5×` higher wealth), **Dynamic Auto-24** beats hard-capped 18-alts, and **Equal-Leverage Vol-Targeting** beats constant leverage at `$100+`.

---

## 2. Exact Strategy Mathematics (`B_AllWeather`)

All features are computed strictly from **completed `1h` bars** aggregated onto **`8h` UTC funding boundaries (`00:00 / 08:00 / 16:00 UTC`)** with `90 days` (`2,160` `1h` bars) of rolling warmup.

### 2.1 Universe (24 Core Pairs, `BTCUSDT` Index 0)
`BTCUSDT`, `ETHUSDT`, `SOLUSDT`, `BNBUSDT`, `XRPUSDT`, `DOGEUSDT`, `ADAUSDT`, `AVAXUSDT`, `LINKUSDT`, `LTCUSDT`, `DOTUSDT`, `UNIUSDT`, `ATOMUSDT`, `NEARUSDT`, `FILUSDT`, `AAVEUSDT`, `BCHUSDT`, `ETCUSDT`, `TRXUSDT`, `ALGOUSDT`, `INJUSDT`, `ARBUSDT`, `SUIUSDT`, `1000PEPEUSDT`.

### 2.2 Market-Neutral Core (`80%` Weight — 6 Zero-Flipped-Sign Pillars)
Every pillar uses hourly Garman-Klass volatility (`45%` 7d + `55%` 20d), causal equal-weight market residual `e = r - beta_20d * ew_r`, rank concentration `sign(u)|u|^1.5 / max(vol_gk, 0.14)`, optional `[1, beta]` orthogonalization (`BN`), `±11%` clip, and causal EMA weight smoothing:
1. **`C03_FundCarry_Slow_DN` (`22.5%`, `DN`, 3.0d EMA):** `-(0.45*fr_14d + 0.40*fr_28d + 0.15*fr_60d)`
2. **`C06_Carry_VolNorm_BN` (`22.5%`, `BN`, 2.3d EMA):** `-fr_blend / max(vol_gk, 0.15)` *(Koijen et al. JFE 2018)*
3. **`C10_Carry_TSDemean_BN` (`15.0%`, `BN`, 2.0d EMA):** `-(fr_7d - ema_60d(fr)) / std_60d(fr)` *(removes static coin carry bias)*
4. **`M03_ResidMOM_Slow_BN` (`12.5%`, `BN`, 3.0d EMA):** `21/42/60d` residual return Sharpe *(Blitz-Huij-Martens 2011)*
5. **`M06_KaufmanER_BN` (`12.5%`, `BN`, 2.3d EMA):** `14/28d` signed Kaufman Efficiency Ratio `sum(e) / sum(|e|)`
6. **`M05_FIP_1h_HighRes_BN` (`15.0%`, `BN`, 2.3d EMA):** `14/28d` fraction of positive hourly residual bars minus `0.5` *(Da-Gurun-Warachka 2014)*

### 2.3 Carry-Adjusted TAMA v2 Directional CTA (`20%` Weight)
- Signal: `0.35*Supertrend(3.0,14) + 0.35*Supertrend(4.0,14) + 0.30*mean(Donchian[8,16,30,60d])`
- Funding adjustment: trims longs linearly when 7d annualized funding `> +20% APR` (floor `0.30×`), boosts shorts earning positive funding (up to `1.30×`), scales short side `0.60×`, inverse-vol weighted (`±12%` cap).
- **Portfolio-Level Netting:** `W_B = norm(clip(0.80*W_MN + 0.20*W_CTA, ±0.14))` **before** order generation so opposing trades cancel internally without paying fees. Verified bit-for-bit parity vs research engine: **`max_abs_diff = 1.11e-16`**.

---

## 3. Codebase Map (Every File Explained)

| File | Responsibility |
| :--- | :--- |
| `config.py` | Single source of truth for all env vars, 24-coin list, Stage 0–3 settings, kill-switches (`REAL` double-locked!). |
| `server.py` | `ThreadingHTTPServer` telemetry (`/`, `/status`, `/health`, `/logs`, `/trades_data`, `/baseline`) + background `TamaV2Runner`. |
| `tama_v2/exchange.py` | Hardened Binance USDT-M REST bridge: clock sync (`-1021`), `exchangeInfo` precision cache, enforces **`CROSSED` margin + `10×` bracket**, **GTX Post-Only Maker-First (45s) → Dust Guard → MARKET Fallback**, deterministic `clientOrderId` (`tv2_{bar_id}_{sym}_{seq}`), `reduceOnly` closes, algo-order cancellation. |
| `tama_v2/data_feed.py` | Parallel `ThreadPoolExecutor` fetcher pulling `2,160` completed `1h` bars (`90d`) + real `fundingRate` across all 24 coins, strictly truncating to completed `8h` UTC boundaries (`close_time < now`) and computing hourly `RV_GK` & `POS_1H`. |
| `tama_v2/alpha_engine.py` | Pure NumPy/Pandas `compute_b_allweather_weights()` (zero Numba, `< 50 MB` RAM, `1.11e-16` parity vs research). |
| `tama_v2/allocator.py` | Dynamic `Auto-24` cardinality-constrained discrete allocator (`$5/$20/$50` `MIN_NOTIONAL`, `stepSize`, `1.4%` hysteresis deadband, `-35%` 24h crash LONG block, **CLOSES/REDUCES executed before OPENS/INCREASES**). |
| `tama_v2/risk_guard.py` | Stateless virtual equity tracker (`max(0, 20 + (margin_bal - 6765.0874))`), hard `$8` floor, `45%/65%` margin-ratio alarms, `-25%/-40%` DD throttle/halt, optional Equal-Lev Vol-Targeting, 15-min reconciliation verifier. |
| `tama_v2/state_store.py` | SQLite telemetry (`rebalances`, `orders`, `reconciliations`, `risk_events`) + parallel `$1,000` full-24-coin paper shadow tracker. |
| `tama_v2/runner.py` | 24/7 `8h` scheduler (`00/08/16 UTC + 20s`) with **exchange-level `clientOrderId` dedup** (survives ephemeral Render wipes without ever double-trading!) and 15-min continuous reconciliation. |
| `tests/test_tama_v2_suite.py` | 4-gate verification suite: bit-for-bit research parity, allocator constraints, 7 risk fire drills, live read-only Testnet dry-run. |
| `check_status.py` | Instant CLI inspection of live exchange balance, virtual equity, open positions, and isolated-margin audit. |
| `emergency_close_all.py` | One-command emergency flatten: cancels all open & algo orders and closes all open positions `reduceOnly`. |

---

## 4. Current Launch Baseline & Staged Deployment Plan

**Recorded Stage 0 Launch Baseline (`2026-12-08 08:30 UTC`):**
- **Testnet Wallet / Margin Balance:** **`$6,765.0874 USDT`** (`0` open positions, `0` open orders)
- **Active Mode:** `STAGE_0_TESTNET_D1_30` · `TAMA_VIRTUAL_EQUITY_START = $20.00` · `5.0×` Gross · **`CROSSED` Margin (`10×` exchange bracket)** · `Auto-24` · `GTX 45s → IOC` · `Vol-Target OFF` · `Hard Floor = $8.00`
- **How to Track Progress Over Days:** Because Render Free has an ephemeral disk, `TAMA v2` computes your exact Stage 0 virtual equity **statelessly directly from Binance**:
  $$\text{Working Virtual Equity} = \max\!\big(0,\; 20.00 + (\text{Exchange Margin Balance} - 6765.0874)\big)$$
  Visit `https://tama-live-bot.onrender.com/` or run `python check_status.py` anytime to see exact PnL since launch, virtual ROI%, live positions, slippage, and reconciliation health.

### Pre-Committed 4-Stage Roadmap (Written Rules — Do Not Chase Short-Term P&L!)

| Stage | Timeline | Config Changes (Env Vars Only) | Pass/Fail Gate |
| :--- | :--- | :--- | :--- |
| **Stage 0A (Testnet)** | **Days 1–30** (`2026-12-08 → 2027-01-07`) | `VIRTUAL_EQUITY_START=20.0`, `5.0× CROSS`, `Auto-24`, `GTX 45s`, `VT=false` | **Operational only:** `0` pyramiding, `0` isolated violations, `0` `-4164` rejects, `0` orphans, `≥ 99.5%` uptime |
| **Stage 0B (Testnet)** | **Days 31–60** (`2027-01-07 → 2027-02-06`) | Raise `TAMA_VIRTUAL_EQUITY_START=100.0` (tests `$20`-tier coin unlocks & larger book!) | Same operational gates + manual kill-switch fire drill |
| **Stage 1 (`$20` REAL)** | **Days 61–90** (30d live friction check) | `TAMA_ENV=REAL`, `TAMA_CONFIRM_REAL_MONEY=I_ACCEPT_REAL_RISK`, `VIRTUAL_EQUITY_START=0`, dedicated `$20` Futures wallet/sub-account, `5.0× CROSS`, `VT=false` | **Friction gate:** Realized slippage `≤ 4 bp/side`, `≥ 8` avg positions (`≥ 4L/4S`), `< 1%` rejects, `0` orphans, `eq ≥ $8` *(P&L sign is NOT a gate!)* |
| **Stage 2 (`$100+` REAL)** | **Day 91+** (Scheduled Add!) | **Add `+$80` on Day 30 if Stage 1 ops pass & `eq ≥ $8` (regardless of green/red!).** Enable `TAMA_VOL_TARGET_ENABLED=true` (`target=0.75`, `[2.0×, 6.0×]`). Bank `$100` cost basis at `$350`. | Evaluate statistical Sharpe only after `≥ 6–9` months (`262+` days). At `$500+`, taper `4.5× → 3.5× → 2.5×` & optionally shadow-test `40–60` coins! |

---

## 5. Server & Hosting Guide (Where TAMA v2 Runs & Will It Run Forever?)

- **Where it runs:** **Render Free Web Service** (`https://tama-live-bot.onrender.com/`, defined in `render.yaml`, `plan: free`, `autoDeploy: true` from GitHub `medicosese/2027bot` branch `main`).
- **Will Render Free run forever automatically?** **NO — read these 3 Render Free rules carefully:**
  1. **15-Minute Idle Spin-Down:** Render Free sleeps any web service that receives zero inbound HTTP requests for 15 minutes. **Fix (100% Free, takes 2 minutes):** Create a free monitor on **UptimeRobot** (`uptimerobot.com`) or **cron-job.org** pinging `https://tama-live-bot.onrender.com/health` every **5 minutes**!
  2. **750 Free Instance Hours / Month:** A month has `720–744` hours, so **1 single Render Free Web Service CAN run 24/7 indefinitely (`744 ≤ 750` hrs/mo)** as long as you keep the 5-minute external ping active and do NOT run a second Render Free web service under the same Render account.
  3. **Ephemeral Disk & US Geo-IP:** Render Free wipes local SQLite/logs on restarts (already mitigated by our stateless Binance reconstruction + `clientOrderId` exchange dedup!). **HOWEVER**, Render Free servers in US regions (`Oregon`/`Ohio`) receive **`HTTP 451`** from **Binance Mainnet (`fapi.binance.com`)** *(Testnet `testnet.binancefuture.com` works fine globally!)*. Therefore:
     - **Stage 0 (Testnet, 60 days):** Render Free + 5-min free UptimeRobot ping is **100% sufficient and free**.
     - **Stage 1+ (Real Mainnet Money):** Migrate to a **non-US always-on server** (e.g., **Render Frankfurt/Singapore** paid Starter `\$7/mo`, **Hetzner EU VPS** `~€4/mo`, or **Oracle Cloud Always-Free ARM VPS** in Frankfurt/Singapore/Tokyo) so `fapi.binance.com` never returns `HTTP 451` and there is zero sleep risk!

---

## 6. Rules for Any Future AI Agent Touching This Repo

1. **NEVER switch `MARGIN_TYPE` from `CROSSED` to `ISOLATED`!** Isolated margin destroys cross-collateralization on market-neutral books and caused `222` liquidations in `1h` testing.
2. **NEVER alter `alpha_engine.py` weights or formulas without running `tests/test_tama_v2_suite.py` AND full zero-lookahead OOS validation.**
3. **NEVER enable `TAMA_ENV=REAL` without explicit operator approval and `TAMA_CONFIRM_REAL_MONEY=I_ACCEPT_REAL_RISK`.**
4. **Always run `python tests/test_tama_v2_suite.py` before pushing any commit to `main`** (Render auto-deploys `main` immediately!).
5. **Operator CLI commands:**
   - Check live status: `python check_status.py`
   - Run full test & dry-run suite: `python tests/test_tama_v2_suite.py`
   - Emergency flatten all positions/orders: `python emergency_close_all.py`


---

## 9. Production Hardening Log — `v2.0.1-B_AllWeather` (2026-12-29)

Following the 20-day live Testnet forensic audit (`2026-12-08 -> 2026-12-28`), all operational findings were permanently fixed:
1. **Post-Norm Single-Asset Bound (`tama_v2/alpha_engine.py`):** Replaced over-tight `<= 0.1401` post-normalization assertion with mathematically verified `<= 0.25` sanity ceiling (6-year `6,775`-bar `P100 = 0.195945`), preserving exact `1.11e-16` bit-for-bit parity with blind-2026 research.
2. **Automated 24/7 Keep-Alive & 8h Health Audit (`.github/workflows/`):** Added `tama_v2_keepalive.yml` (pings `/health` every 3.5 min on a 10-min schedule, 100% free unlimited minutes on public repo `medicosese/2027bot`) and `tama_v2_8h_audit.yml` (verifies `last_bar_end_utc`, `recon_healthy`, and zero errors 15 min after every `00/08/16 UTC` rebalance).
3. **Exponential Retry Backoff & Startup Reconciliation (`tama_v2/runner.py`, `server.py`):** Added `60s -> 180s -> 600s -> 1800s` per-bar error backoff (eliminating tight API retry loops), immediate startup reconciliation so `/status` always reports true virtual equity within 2s of boot, 1-call `/fapi/v1/income` (`COMMISSION`) exchange deduplication across container restarts, and `/health` keep-alive ping counters.
4. **Execution Polish (`tama_v2/allocator.py`, `tama_v2/exchange.py`, `tama_v2/data_feed.py`):** Added floored-lot `MIN_NOTIONAL` pre-check in allocator, brief fill-confirmation re-poll on MARKET fallbacks, and clean zero-warning NaN-safe cross-sectional mean guards.
5. **Stage 0 Clean Operational Clock:** Financial ledger remains unbroken from `2026-12-08` (`$6,765.0874` baseline); the 60-day operational uptime clock restarts cleanly from **`2026-12-29 -> 2027-02-27`** (Day 30 virtual equity scale-up to `$100` on `2027-01-28` also refreshes GitHub's 60-day scheduled workflow clock).
