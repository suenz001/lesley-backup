
import ccxt
import json

def list_all_balances():
    try:
        with open("/home/ubuntu/.openclaw/workspace/credentials/binance_api.json", "r") as f:
            creds = json.load(f)
        
        exchange = ccxt.binance({
            'apiKey': creds['api_key'],
            'secret': creds['secret_key'],
            'enableRateLimit': True,
        })
        balances = exchange.fetch_balance()
        non_zero = {k: v for k, v in balances['total'].items() if v > 0}
        print(f"Non-zero Spot Balances: {non_zero}")
        
        futures_exchange = ccxt.binance({
            'apiKey': creds['api_key'],
            'secret': creds['secret_key'],
            'enableRateLimit': True,
            'options': {'defaultType': 'future'}
        })
        f_balances = futures_exchange.fetch_balance()
        f_non_zero = {k: v for k, v in f_balances['total'].items() if v > 0}
        print(f"Non-zero Futures Balances: {f_non_zero}")

    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    list_all_balances()
