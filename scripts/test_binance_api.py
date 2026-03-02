import ccxt
import json

def test_binance_connection():
    try:
        with open("credentials/binance_api.json", "r") as f:
            creds = json.load(f)
        
        exchange = ccxt.binance({
            'apiKey': creds["api_key"],
            'secret': creds["secret_key"],
            'enableRateLimit': True,
        })
        
        # Test connection by fetching account info
        balance = exchange.fetch_balance()
        # Filter for non-zero balances to confirm it works
        non_zero = {k: v for k, v in balance['total'].items() if v > 0}
        
        return {
            "success": True,
            "message": "Successfully connected to Binance!",
            "balances": non_zero
        }
    except Exception as e:
        return {
            "success": False,
            "error": str(e)
        }

if __name__ == "__main__":
    result = test_binance_connection()
    print(json.dumps(result, indent=2, ensure_ascii=False))
