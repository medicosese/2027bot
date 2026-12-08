"""
Operator Utility: Instant live account, positions, virtual equity, and reconciliation check.
Usage: python check_status.py
"""
import sys
import json
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding="utf-8")

import config
from tama_v2.exchange import BinanceFuturesExchange
from tama_v2.risk_guard import RiskGuard


def main():
    ex = BinanceFuturesExchange(config.ACTIVE_API_KEY, config.ACTIVE_API_SECRET, config.USE_TESTNET)
    rg = RiskGuard(
        virtual_equity_start=config.VIRTUAL_EQUITY_START,
        testnet_baseline_wallet=config.TESTNET_BASELINE_WALLET,
        use_testnet=config.USE_TESTNET,
        target_gross_leverage=config.TARGET_GROSS_LEVERAGE,
    )
    acc = ex.get_account_summary()
    oo = ex.get_open_orders()
    recon = rg.check_reconciliation(acc, oo, None)

    print("=" * 78)
    print(f"TAMA v2 LIVE EXCHANGE STATUS | ENV={config.EXECUTION_ENV} | STAGE={config.DEPLOYMENT_STAGE}")
    print("=" * 78)
    print(f"  Exchange Wallet Balance : ${acc['wallet_balance']:,.4f} USDT")
    print(f"  Exchange Margin Balance : ${acc['margin_balance']:,.4f} USDT (uPnL: {acc['unrealized_pnl']:+.4f})")
    print(f"  Exchange Margin Ratio   : {acc['margin_ratio_pct']:.3f}%")
    if config.USE_TESTNET and config.VIRTUAL_EQUITY_START > 0:
        print(f"  Stage-0 Baseline Wallet : ${config.TESTNET_BASELINE_WALLET:,.4f} USDT")
        print(f"  Virtual Working Equity  : ${recon['working_equity']:,.4f} USDT (Start=${config.VIRTUAL_EQUITY_START:.2f}, PnL={recon['pnl_since_start']:+.4f})")
    print(f"  Gross / Net Exposure    : ${acc['gross_notional']:,.2f} / {acc['net_notional']:+.2f} USDT ({recon['effective_leverage']:.2f}x working)")
    print(f"  Open Positions / Orders : {recon['n_positions']} ({recon['n_long']}L / {recon['n_short']}S) | Open Orders: {len(oo)}")
    print(f"  Isolated Violations     : {recon['isolated_violations']}")
    if acc["positions"]:
        print("\n  ACTIVE POSITIONS:")
        for sym, p in sorted(acc["positions"].items(), key=lambda kv: -kv[1]["notional"]):
            side = "LONG " if p["qty"] > 0 else "SHORT"
            mtype = "ISO!" if p["isolated"] else "CROSS"
            print(f"    {sym:<13} {side} qty={p['qty']:<10g} notl=${p['notional']:>7.2f} entry={p['entry_price']:<10.5g} mark={p['mark_price']:<10.5g} uPnL={p['unrealized_pnl']:>+7.4f} [{mtype} {p['leverage']}x]")
    print("=" * 78)


if __name__ == "__main__":
    main()
