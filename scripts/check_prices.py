import ccxt
import json

def get_crypto_prices():
    exchange = ccxt.binance()
    # Fetch BTC/USDT and ADA/USDT
    btc = exchange.fetch_ticker('BTC/USDT')
    ada = exchange.fetch_ticker('ADA/USDT')
    
    # For USDT/TWD, we might need another source or estimate
    # Let's try to get USD/TWD from a public API or just use a fixed rate if unavailable
    # Actually, let's try to fetch USDT/TWD from a different exchange if possible, or just assume 32.0 for now if we can't get it.
    # But wait, MAX exchange has USDT/TWD.
    
    return {
        "BTC_USDT": btc['last'],
        "ADA_USDT": ada['last']
    }

def main():
    prices = get_crypto_prices()
    print(json.dumps(prices, indent=2))

if __name__ == "__main__":
    main()
