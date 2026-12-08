"""
TAMA v2 — PRODUCTION CONFIGURATION (B_AllWeather | 8h Funding-Aligned | CROSS Margin)
=====================================================================================
Single source of truth for Stage 0 (60d Testnet), Stage 1 ($20 Live), Stage 2 ($100+),
and Stage 3 ($500 -> $30k). All critical parameters are overridable via environment
variables (render.yaml / .env) without editing source code.
"""
import os
from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(dotenv_path=os.path.join(BASE_DIR, ".env"))


def _env_bool(key: str, default: bool = False) -> bool:
    val = os.getenv(key)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


def _env_float(key: str, default: float) -> float:
    val = os.getenv(key)
    return float(val) if val is not None and val.strip() != "" else default


def _env_int(key: str, default: int) -> int:
    val = os.getenv(key)
    return int(val) if val is not None and val.strip() != "" else default


# ── VERSION & STAGE METADATA ────────────────────────────────────────────────
ENGINE_VERSION = "2.0.0-B_AllWeather"
DEPLOYMENT_STAGE = os.getenv("TAMA_STAGE", "STAGE_0_TESTNET_D1_30").upper()

# ── ENVIRONMENT & EXCHANGE ENDPOINTS ────────────────────────────────────────
# 'TESTNET' -> https://testnet.binancefuture.com
# 'REAL'    -> https://fapi.binance.com
EXECUTION_ENV = os.getenv("TAMA_ENV", "TESTNET").strip().upper()
USE_TESTNET = EXECUTION_ENV != "REAL"
DRY_RUN = _env_bool("TAMA_DRY_RUN", False)  # Computes signals & logs orders without submitting

# ── MASTER KILL-SWITCHES (STAGE 0 TESTNET ON; REAL MONEY DOUBLE-LOCKED OFF) ─
# Testnet defaults to true for Stage 0 60-day run (set TAMA_TRADING_ENABLED=false to halt anytime).
# REAL mainnet ALWAYS defaults to false AND requires TAMA_CONFIRM_REAL_MONEY=I_ACCEPT_REAL_RISK!
TRADING_ENABLED = _env_bool("TAMA_TRADING_ENABLED", True if USE_TESTNET else False)
CONFIRM_REAL_MONEY = os.getenv("TAMA_CONFIRM_REAL_MONEY", "").strip() == "I_ACCEPT_REAL_RISK"

# Live Binance Credentials (loaded from env / .env; Testnet demo fallback preserved for Render continuity)
TESTNET_API_KEY = os.getenv(
    "BINANCE_TESTNET_KEY",
    "FDxE4FGFdMnu2Vbi28BmxUxDWOv0JpKFDMYEyoevet4jUoc4u0drCQDg7mkdm2cZ",
).strip()
TESTNET_API_SECRET = os.getenv(
    "BINANCE_TESTNET_SECRET",
    "gNmxDxB2V0d5mTwEM0Gm1maipDC5LShul9TsvAUGVtXLzliMt9zoy78hfRzxjqeX",
).strip()
REAL_API_KEY = os.getenv("BINANCE_API_KEY", "").strip()
REAL_API_SECRET = os.getenv("BINANCE_API_SECRET", "").strip()

ACTIVE_API_KEY = TESTNET_API_KEY if USE_TESTNET else REAL_API_KEY
ACTIVE_API_SECRET = TESTNET_API_SECRET if USE_TESTNET else REAL_API_SECRET

# Safety gate: never allow live REAL orders without explicit confirmation token
if not USE_TESTNET and TRADING_ENABLED and not CONFIRM_REAL_MONEY:
    TRADING_ENABLED = False

# ── VERIFIED 24-COIN CORE UNIVERSE (BTCUSDT ALWAYS INDEX 0) ─────────────────
CORE_24_SYMBOLS = [
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT",
    "ADAUSDT", "AVAXUSDT", "LINKUSDT", "LTCUSDT", "DOTUSDT", "UNIUSDT",
    "ATOMUSDT", "NEARUSDT", "FILUSDT", "AAVEUSDT", "BCHUSDT", "ETCUSDT",
    "TRXUSDT", "ALGOUSDT", "INJUSDT", "ARBUSDT", "SUIUSDT", "1000PEPEUSDT",
]
# Dynamic Auto-24 allocator automatically skips coins whose MIN_NOTIONAL > 40% of one side's budget
# (so at $20 @ 5.0x it naturally trades $5-tier alts, unlocking ETH/BTC automatically as equity grows!)

# ── STRATEGY PARAMETERS (LOCKED B_AllWeather | 8h FUNDING-ALIGNED) ──────────
REBALANCE_HOURS = _env_int("TAMA_REBALANCE_HOURS", 8)       # 00:00 / 08:00 / 16:00 UTC
REBALANCE_BUFFER_SEC = _env_int("TAMA_REBALANCE_BUFFER_SEC", 20)  # Wait 20s after boundary for complete bar & funding
WARMUP_1H_BARS = _env_int("TAMA_WARMUP_1H_BARS", 2160)      # 90 days of 1h bars (covers 60d funding/mom + EMA warmup)
SIGNAL_MIN_WARMUP_DAYS = 20

# Portfolio weights (LOCKED — ZERO FLIPPED SIGNS — DO NOT MODIFY WITHOUT NEW BLIND VALIDATION)
MN_CORE_WEIGHT = 0.80
CTA_SLEEVE_WEIGHT = 0.20
MAX_SINGLE_ASSET_WEIGHT = 0.14
REBALANCE_DEADBAND = _env_float("TAMA_DEADBAND", 0.014)     # 1.4% relative weight hysteresis

# ── CAPITAL, LEVERAGE & MARGIN ARCHITECTURE (CONSENSUS STAGE 0 -> STAGE 3) ──
# ALWAYS CROSS MARGIN inside a dedicated wallet/sub-account (NEVER Isolated on MN books!)
MARGIN_TYPE = "CROSSED"
EXCHANGE_LEVERAGE_BRACKET = _env_int("TAMA_EXCHANGE_LEVERAGE", 10)  # 10x exchange bracket gives margin headroom for 5x gross!
TARGET_GROSS_LEVERAGE = _env_float("TAMA_TARGET_GROSS_LEVERAGE", 5.0)

# Stateless Virtual Equity Tracking for Stage 0 Testnet:
# On Testnet ($6,765.0874 wallet), VIRTUAL_EQUITY_START=20.0 (Days 1-30) or 100.0 (Days 31-60)
# lets the bot fire real $5-$10 constrained orders matching Stage 1/2 1-to-1!
# Live virtual equity = max(0, VIRTUAL_EQUITY_START + (exchange_margin_balance - TESTNET_BASELINE_WALLET)).
# Set TAMA_VIRTUAL_EQUITY_START=0 on REAL mainnet to use full dedicated exchange wallet directly!
VIRTUAL_EQUITY_START = _env_float("TAMA_VIRTUAL_EQUITY_START", 20.0 if USE_TESTNET else 0.0)
TESTNET_BASELINE_WALLET = _env_float("TAMA_TESTNET_BASELINE_WALLET", 6765.0874)

# Equal-Leverage Causal Volatility Targeting (OFF in Stage 0 & Stage 1; ON at $100+ Stage 2!)
VOL_TARGET_ENABLED = _env_bool("TAMA_VOL_TARGET_ENABLED", False)
VOL_TARGET_ANN = _env_float("TAMA_VOL_TARGET_ANN", 0.75)    # ~75% ann vol (~5x base on 15% unlevered vol)
VOL_TARGET_MIN_LEV = _env_float("TAMA_VOL_TARGET_MIN_LEV", 2.0)
VOL_TARGET_MAX_LEV = _env_float("TAMA_VOL_TARGET_MAX_LEV", 6.0)

# Allocator Discrete Lot Sizing Constraints
SLOT_NOTIONAL_BUFFER = _env_float("TAMA_SLOT_BUFFER_USD", 6.20)  # Safe headroom above $5 MIN_NOTIONAL
MIN_NOTL_HEADROOM_MULT = 1.06
MAX_SINGLE_SIDE_MIN_NOTL_FRAC = 0.40  # Skip coin if its MIN_NOTIONAL > 40% of one side's budget

# ── ORDER ROUTING (GTX MAKER-FIRST -> IOC FALLBACK WITH DUST GUARD) ─────────
USE_GTX_MAKER_FIRST = _env_bool("TAMA_USE_GTX_MAKER", True)
GTX_WAIT_SECONDS = _env_int("TAMA_GTX_WAIT_SEC", 45)        # Passive maker fill window at top-of-book
GTX_POLL_INTERVAL_SEC = 3
GTX_REPRICE_TICKS = 0                                        # Place strictly at Best Bid (buy) / Best Ask (sell)

# ── HARD INSTITUTIONAL RISK CIRCUIT BREAKERS ────────────────────────────────
# 1. Hard bullet equity floor (below $8 on a $20 bullet, diversification breaks down -> halt & flatten!)
HARD_MIN_EQUITY_USD = _env_float("TAMA_HARD_MIN_EQUITY_USD", 8.0)
# 2. Exchange margin ratio protection (maintMargin / marginBalance)
MARGIN_RATIO_DELEVER_PCT = _env_float("TAMA_MARGIN_DELEVER_PCT", 45.0)
MARGIN_RATIO_FLATTEN_PCT = _env_float("TAMA_MARGIN_FLATTEN_PCT", 65.0)
# 3. Peak-to-trough virtual/live equity drawdown protection
DD_THROTTLE_PCT = _env_float("TAMA_DD_THROTTLE_PCT", 25.0)  # Cut gross leverage by 50%
DD_HALT_PCT = _env_float("TAMA_DD_HALT_PCT", 40.0)          # Emergency flatten & halt (except when bullet floor hits first)
# 4. Single-coin flash crash / rug / delisting guard
SINGLE_COIN_24H_CRASH_PCT = _env_float("TAMA_COIN_CRASH_PCT", 35.0)  # Block/close LONG if coin drops > 35% in 24h

# ── RECONCILIATION, SHADOW TRACKING & STORAGE ───────────────────────────────
RECON_INTERVAL_SEC = _env_int("TAMA_RECON_INTERVAL_SEC", 900)  # 15-minute reconciliation check
SHADOW_START_EQUITY = _env_float("TAMA_SHADOW_EQUITY", 1000.0) # Parallel $1,000 full 24-coin paper tracker
DATA_DIR = os.path.join(BASE_DIR, "data")
LOGS_DIR = os.path.join(BASE_DIR, "logs")
DB_PATH = os.path.join(DATA_DIR, "tama_v2_state.db")
BASELINE_FILE = os.path.join(BASE_DIR, "BASELINE_STAGE0_TESTNET.json")

os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(LOGS_DIR, exist_ok=True)
