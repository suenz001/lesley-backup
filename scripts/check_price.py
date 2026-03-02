import ccxt
import json

with open('/home/ubuntu/.openclaw/workspace/credentials/binance_api.json', 'r') as f:
    creds = json.load(f)

exchange = ccxt.binance({
    'apiKey': creds['api_key'],
    'secret': creds['secret_key'],
    'enableRateLimit': True,
    'options': {'defaultType': 'future'}
})

ticker = exchange.fetch_ticker('BTC/USDT')
print(f"BTC Price: {ticker['last']}")
