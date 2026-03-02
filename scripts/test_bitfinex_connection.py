import ccxt
import json

def test_bitfinex_connection():
    with open('/home/ubuntu/.openclaw/workspace/credentials/bitfinex_api.json', 'r') as f:
        creds = json.load(f)
    
    exchange = ccxt.bitfinex({
        'apiKey': creds['access_key'],
        'secret': creds['secret_key'],
        'version': 'v2'
    })
    
    try:
        # Fetch funding wallets
        balances = exchange.private_post_auth_r_wallets()
        funding_usdt = 0
        for b in balances:
            if b[0] == 'funding' and b[1] == 'UST': # Bitfinex uses UST for USDT
                funding_usdt = b[4]
        
        print(json.dumps({
            "success": True,
            "message": "Successfully connected to Bitfinex!",
            "funding_usdt_balance": funding_usdt
        }))
    except Exception as e:
        print(json.dumps({
            "success": False,
            "error": str(e)
        }))

if __name__ == "__main__":
    test_bitfinex_connection()
