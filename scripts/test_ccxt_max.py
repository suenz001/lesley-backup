import ccxt
import json

def test_ccxt_max():
    with open("credentials/max_api.json", "r") as f:
        creds = json.load(f)
    
    exchange = ccxt.max({
        'apiKey': creds["access_key"],
        'secret': creds["secret_key"],
    })
    
    try:
        balance = exchange.fetch_balance()
        # Just print non-zero balances to keep it clean
        result = {k: v for k, v in balance['total'].items() if v > 0}
        return {"success": True, "balances": result}
    except Exception as e:
        return {"success": False, "error": str(e)}

if __name__ == "__main__":
    print(json.dumps(test_ccxt_max(), indent=2, ensure_ascii=False))
