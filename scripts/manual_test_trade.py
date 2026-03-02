import ccxt
import json

def manual_trade(symbol, side, amount_usdt, leverage):
    with open("/home/ubuntu/.openclaw/workspace/credentials/binance_api.json", "r") as f:
        creds = json.load(f)

    exchange = ccxt.binance({
        'apiKey': creds['api_key'],
        'secret': creds['secret_key'],
        'enableRateLimit': True,
        'options': {'defaultType': 'future'}
    })

    try:
        # Set leverage
        exchange.set_leverage(leverage, symbol)
        
        ticker = exchange.fetch_ticker(symbol)
        price = ticker['last']
        amount = amount_usdt * leverage / price
        
        if side == 'buy':
            order = exchange.create_market_buy_order(symbol, amount)
        else:
            order = exchange.create_market_sell_order(symbol, amount)
            
        print(json.dumps({"status": "success", "order": order}))
    except Exception as e:
        print(json.dumps({"status": "error", "message": str(e)}))

if __name__ == "__main__":
    # Manual test as requested by Master: Buy 50 USDT of BTC at 3x leverage
    manual_trade('BTC/USDT:USDT', 'buy', 50, 3)
