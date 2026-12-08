"""
Operator Utility: Emergency Kill-Switch — Cancels ALL open & algo orders and flattens ALL positions.
Usage: python emergency_close_all.py
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding="utf-8")

import config
from tama_v2.exchange import BinanceFuturesExchange


def main():
    ex = BinanceFuturesExchange(config.ACTIVE_API_KEY, config.ACTIVE_API_SECRET, config.USE_TESTNET)
    print(f"[EMERGENCY FLATTEN] Target={config.EXECUTION_ENV} ({ex.base_url})")
    cancelled = ex.cancel_all_open_orders(config.CORE_24_SYMBOLS)
    res = ex.flatten_all_positions(reason="OPERATOR_EMERGENCY_CLI")
    acc = ex.get_account_summary()
    oo = ex.get_open_orders()
    print(f"  Cancelled batches : {cancelled}")
    print(f"  Closed positions  : {len(res)}")
    print(f"  Remaining open    : {len(acc['positions'])} positions | {len(oo)} open orders")
    print(f"  Final Cash Balance: ${acc['wallet_balance']:,.4f} USDT")


if __name__ == "__main__":
    main()
