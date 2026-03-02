import ccxt

def get_price(symbol):
    try:
        exchange = ccxt.binance()
        ticker = exchange.fetch_ticker(symbol)
        return ticker['last']
    except Exception as e:
        return f"Error: {e}"

print(f"BTC/USDT: {get_price('BTC/USDT')}")
print(f"ADA/USDT: {get_price('ADA/USDT')}")
