# TAMA v2 — Institutional Multi-Alpha Perpetual Futures Bot (`B_AllWeather`)

**Version:** `2.0.0-B_AllWeather` &nbsp;|&nbsp; **Status:** Stage 0 — 60-Day Binance Futures Testnet Operational Gate  
**Live Telemetry:** `https://tama-live-bot.onrender.com/` (`/status`, `/health`, `/logs`, `/trades_data`, `/baseline`)

> Start here for full architecture, mathematics, Stage 0–3 roadmap, server setup, and agent handover rules:  
> **[`TAMA_V2_MASTER_GUIDE.md`](./TAMA_V2_MASTER_GUIDE.md)**

## Verified Highlights (Pure Binance Futures `2021–2026`, `8 bp/side = 16 bp RT` Full Taker)
- **Blind `2026` Lockbox (`2026-01 → 2026-12-07`, BTC `-45.4%`):** **`SR = +2.43`** (`+38.1%`, `6.2%` MDD unlevered)
- **Full 6-Year (`2021–2026`):** **`SR = +2.44`** (`t = 5.95`, `6/6` winning years, `25/25` stable parameter cells)
- **Ex-2021 Realistic (`2022–2026`):** **`SR = +1.94`**
- **Production Parity vs Research Engine:** **`max_abs_diff = 1.11e-16`** (pure NumPy, zero Numba)

## Quick Commands
```bash
python tests/test_tama_v2_suite.py   # Run parity, allocator, risk fire drills & live Testnet dry-run
python check_status.py               # Inspect live Testnet/Mainnet balance, virtual equity & positions
python emergency_close_all.py        # Emergency kill-switch: cancel all orders/algos & flatten all positions
```

## Documentation Archive
- [`TAMA_V2_MASTER_GUIDE.md`](./TAMA_V2_MASTER_GUIDE.md) — Complete engineering, operations & future-agent handover guide
- [`BASELINE_STAGE0_TESTNET.json`](./BASELINE_STAGE0_TESTNET.json) — Immutable Stage 0 launch balance (`$6,765.0874`) & settings
- [`docs/TAMA_V2_ALPHA_RESEARCH_BLUEPRINT.md`](./docs/TAMA_V2_ALPHA_RESEARCH_BLUEPRINT.md) — Full 3-round PhD research report & 5 charts
- [`docs/TAMA_PHD_FORENSIC_AUDIT_DEC2026.md`](./docs/TAMA_PHD_FORENSIC_AUDIT_DEC2026.md) — TAMA v1 forensic post-mortem & 4 charts
