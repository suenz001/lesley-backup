import json
import os
import time

LEDGER_FILE = "memory/sim_trading_v2.json"

def init_ledger():
    if os.path.exists(LEDGER_FILE):
        return
    
    data = {
        "start_time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
        "last_update": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
        "cash_usdt": 1000.0,
        "holdings": {}, # { "BTC": {"amount": 0.0, "avg_price": 0.0} }
        "history": [],
        "total_value_usdt": 1000.0
    }
    
    os.makedirs(os.path.dirname(LEDGER_FILE), exist_ok=True)
    with open(LEDGER_FILE, "w") as f:
        json.dump(data, f, indent=2)

if __name__ == "__main__":
    init_ledger()
    print(f"Ledger initialized at {LEDGER_FILE}")
