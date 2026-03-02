import requests
import json

def get_twd_price():
    try:
        url = "https://api.coingecko.com/api/v3/simple/price?ids=tether,cardano,bitcoin&vs_currencies=twd,usd"
        response = requests.get(url)
        return response.json()
    except Exception as e:
        return {"error": str(e)}

if __name__ == "__main__":
    print(json.dumps(get_twd_price(), indent=2))
