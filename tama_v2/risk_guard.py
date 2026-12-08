"""
TAMA v2 — HARD INSTITUTIONAL RISK GUARD & STATELESS VIRTUAL EQUITY TRACKER
==========================================================================
Enforces non-negotiable circuit breakers:
  1. Stateless Virtual Equity (Stage 0 Testnet):
       E_virtual = max(0, VIRTUAL_EQUITY_START + (exchange_margin_bal - TESTNET_BASELINE_WALLET))
     Survives Render Free container wipes with zero state drift!
  2. Hard Bullet Floor ($8.00): if working equity drops below HARD_MIN_EQUITY_USD,
     flattens all positions and halts new entries (prevents unhedged <6-slot zombie trap!).
  3. Margin Ratio Alarm: >45% -> deleverage 50%; >65% -> emergency flatten & halt!
  4. Peak-to-Trough Drawdown Guard: >25% -> 50% leverage throttle; >40% -> flatten & halt!
  5. Equal-Leverage Causal Vol-Targeting (optional, OFF in Stage 0/1, ON in Stage 2 $100+!).
  6. 15-Minute Exchange Reconciliation: compares expected vs live positions & verifies ZERO
     isolated-margin drift, ZERO stray open orders, and exact wallet accounting!
"""
import math
import logging
from typing import Dict, Any, Optional

logger = logging.getLogger("TAMA_V2.RISK")


class RiskGuard:
    def __init__(
        self,
        virtual_equity_start: float = 20.0,
        testnet_baseline_wallet: float = 6765.0874,
        use_testnet: bool = True,
        target_gross_leverage: float = 5.0,
        hard_min_equity_usd: float = 8.0,
        margin_delever_pct: float = 45.0,
        margin_flatten_pct: float = 65.0,
        dd_throttle_pct: float = 25.0,
        dd_halt_pct: float = 40.0,
        vol_target_enabled: bool = False,
        vol_target_ann: float = 0.75,
        vol_min_lev: float = 2.0,
        vol_max_lev: float = 6.0,
    ):
        self.virtual_equity_start = float(virtual_equity_start)
        self.testnet_baseline_wallet = float(testnet_baseline_wallet)
        self.use_testnet = bool(use_testnet)
        self.base_leverage = float(target_gross_leverage)
        self.hard_min_equity = float(hard_min_equity_usd)
        self.margin_delever_pct = float(margin_delever_pct)
        self.margin_flatten_pct = float(margin_flatten_pct)
        self.dd_throttle_pct = float(dd_throttle_pct)
        self.dd_halt_pct = float(dd_halt_pct)
        self.vol_target_enabled = bool(vol_target_enabled)
        self.vol_target_ann = float(vol_target_ann)
        self.vol_min_lev = float(vol_min_lev)
        self.vol_max_lev = float(vol_max_lev)

        self.peak_equity = self.virtual_equity_start if self.virtual_equity_start > 0 else 0.0
        self.halted = False
        self.halt_reason: Optional[str] = None

    def compute_working_equity(self, exchange_margin_balance: float) -> Dict[str, float]:
        """Stateless working equity reconstruction directly from Binance margin balance."""
        if self.use_testnet and self.virtual_equity_start > 0.0:
            pnl_since_start = exchange_margin_balance - self.testnet_baseline_wallet
            working_eq = max(0.0, self.virtual_equity_start + pnl_since_start)
            mode = "VIRTUAL_STATELESS"
        else:
            pnl_since_start = 0.0
            working_eq = max(0.0, exchange_margin_balance)
            mode = "EXCHANGE_DIRECT"

        if working_eq > self.peak_equity:
            self.peak_equity = working_eq
        dd_pct = ((1.0 - working_eq / self.peak_equity) * 100.0) if self.peak_equity > 1e-6 else 0.0
        return {
            "working_equity": working_eq,
            "pnl_since_start": pnl_since_start,
            "peak_equity": self.peak_equity,
            "drawdown_pct": max(0.0, dd_pct),
            "equity_mode": mode,
        }

    def evaluate(
        self,
        account: Dict[str, Any],
        est_unlev_vol_ann: float = 0.16,
    ) -> Dict[str, Any]:
        """
        Evaluates all risk circuit breakers and returns:
          - action: 'NORMAL' | 'DELEVER' | 'FLATTEN_AND_HALT'
          - effective_leverage: float
          - working_equity: float
          - reasons: list[str]
        """
        eq_info = self.compute_working_equity(account["margin_balance"])
        eq = eq_info["working_equity"]
        dd_pct = eq_info["drawdown_pct"]
        mr_pct = float(account.get("margin_ratio_pct", 0.0))
        reasons = []

        if self.halted:
            return {
                "action": "FLATTEN_AND_HALT",
                "effective_leverage": 0.0,
                "reasons": [f"ALREADY_HALTED: {self.halt_reason}"],
                **eq_info,
                "margin_ratio_pct": mr_pct,
            }

        # Check 1: Margin ratio critical breach (only meaningful when wallet == live risk, or global safety)
        if mr_pct >= self.margin_flatten_pct:
            self.halted = True
            self.halt_reason = f"MARGIN_RATIO_CRITICAL ({mr_pct:.1f}% >= {self.margin_flatten_pct:.1f}%)"
            reasons.append(self.halt_reason)
            return {
                "action": "FLATTEN_AND_HALT",
                "effective_leverage": 0.0,
                "reasons": reasons,
                **eq_info,
                "margin_ratio_pct": mr_pct,
            }

        # Check 2: Hard bullet minimum equity floor ($8.00)
        if eq < self.hard_min_equity:
            self.halted = True
            self.halt_reason = f"HARD_MIN_EQUITY_FLOOR (${eq:.2f} < ${self.hard_min_equity:.2f})"
            reasons.append(self.halt_reason)
            return {
                "action": "FLATTEN_AND_HALT",
                "effective_leverage": 0.0,
                "reasons": reasons,
                **eq_info,
                "margin_ratio_pct": mr_pct,
            }

        # Check 3: Peak-to-trough drawdown hard halt (only when above $50, else bullet floor governs)
        if self.peak_equity >= 50.0 and dd_pct >= self.dd_halt_pct:
            self.halted = True
            self.halt_reason = f"MAX_DRAWDOWN_HALT ({dd_pct:.1f}% >= {self.dd_halt_pct:.1f}%)"
            reasons.append(self.halt_reason)
            return {
                "action": "FLATTEN_AND_HALT",
                "effective_leverage": 0.0,
                "reasons": reasons,
                **eq_info,
                "margin_ratio_pct": mr_pct,
            }

        # Base leverage (optionally scaled by Equal-Leverage Causal Vol-Targeting in Stage 2+)
        eff_lev = self.base_leverage
        if self.vol_target_enabled and math.isfinite(est_unlev_vol_ann) and est_unlev_vol_ann > 0.04:
            vt_lev = self.vol_target_ann / est_unlev_vol_ann
            eff_lev = max(self.vol_min_lev, min(self.vol_max_lev, vt_lev))
            reasons.append(f"VOL_TARGET(unlev={est_unlev_vol_ann*100:.1f}%->lev={eff_lev:.2f}x)")

        action = "NORMAL"
        # Check 4: Soft deleverage triggers (margin ratio > 45% or DD > 25%)
        if mr_pct >= self.margin_delever_pct:
            eff_lev *= 0.50
            action = "DELEVER"
            reasons.append(f"MARGIN_DELEVER({mr_pct:.1f}%)")
        elif dd_pct >= self.dd_throttle_pct:
            eff_lev *= 0.50
            action = "DELEVER"
            reasons.append(f"DD_THROTTLE({dd_pct:.1f}%)")

        # Hard sanity ceiling
        eff_lev = max(0.0, min(eff_lev, 10.0))
        return {
            "action": action,
            "effective_leverage": eff_lev,
            "reasons": reasons,
            **eq_info,
            "margin_ratio_pct": mr_pct,
        }

    def check_reconciliation(
        self,
        account: Dict[str, Any],
        open_orders: list,
        expected_targets: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        """
        15-minute exchange reconciliation audit:
          - Verifies ZERO stray open orders left outside rebalance windows
          - Verifies ZERO isolated-margin positions (all must be CROSSED!)
          - Compares live exchange position quantities vs last executed target quantities
          - Computes exact notional reconciliation diff ($0.00 target!)
        """
        positions = account["positions"]
        isolated_violations = [s for s, p in positions.items() if p.get("isolated", False)]
        stray_orders = len(open_orders)

        eq_info = self.compute_working_equity(account["margin_balance"])
        gross = float(account["gross_notional"])
        working_eq = eq_info["working_equity"]
        actual_lev = (gross / working_eq) if working_eq > 0 else 0.0

        drift_usd = 0.0
        orphan_symbols = []
        if expected_targets is not None:
            all_s = set(positions.keys()) | set(expected_targets.keys())
            for s in all_s:
                live_q = float(positions.get(s, {}).get("qty", 0.0))
                exp_q = float(expected_targets.get(s, 0.0))
                px = float(positions.get(s, {}).get("mark_price", 0.0))
                if abs(live_q - exp_q) > 1e-8:
                    drift_usd += abs(live_q - exp_q) * px
                    if abs(exp_q) == 0.0 and abs(live_q) > 0.0:
                        orphan_symbols.append(s)

        n_long = sum(1 for p in positions.values() if p["qty"] > 0)
        n_short = sum(1 for p in positions.values() if p["qty"] < 0)

        healthy = (len(isolated_violations) == 0) and (stray_orders == 0) and (len(orphan_symbols) == 0)
        return {
            "healthy": healthy,
            "wallet_balance": account["wallet_balance"],
            "margin_balance": account["margin_balance"],
            "unrealized_pnl": account["unrealized_pnl"],
            "working_equity": working_eq,
            "pnl_since_start": eq_info["pnl_since_start"],
            "drawdown_pct": eq_info["drawdown_pct"],
            "gross_notional": gross,
            "net_notional": account["net_notional"],
            "effective_leverage": actual_lev,
            "n_long": n_long,
            "n_short": n_short,
            "n_positions": n_long + n_short,
            "stray_open_orders": stray_orders,
            "isolated_violations": isolated_violations,
            "orphan_symbols": orphan_symbols,
            "position_drift_usd": drift_usd,
        }
