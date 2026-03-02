
import ccxt
import json

def check_binance_permissions():
    try:
        with open("/home/ubuntu/.openclaw/workspace/credentials/binance_api.json", "r") as f:
            creds = json.load(f)
        
        # Spot Check
        exchange = ccxt.binance({
            'apiKey': creds['api_key'],
            'secret': creds['secret_key'],
            'enableRateLimit': True,
        })
        spot_balances = exchange.fetch_balance()
        spot_usdt = spot_balances.get('USDT', {}).get('free', 0)
        print(f"Spot USDT: {spot_usdt}")
        
        # Futures Check
        futures_exchange = ccxt.binance({
            'apiKey': creds['api_key'],
            'secret': creds['secret_key'],
            'enableRateLimit': True,
            'options': {'defaultType': 'future'}
        })
        # Try to fetch futures balance
        f_balances = futures_exchange.fetch_balance()
        f_usdt = f_balances.get('USDT', {}).get('free', 0)
        print(f"Futures USDT: {f_usdt}")
        
        # Check permissions via privateGetAccount if possible for spot
        acc = exchange.privateGetAccount()
        print(f"Spot canTrade: {acc.get('canTrade')}")

    except Exception as e:
        print(f"Error checking Binance: {e}")

if __name__ == "__main__":
    check_binance_permissions()
