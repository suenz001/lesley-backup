import hmac
import hashlib
import base64
import time
import json
import requests

def get_max_balance(access_key, secret_key):
    base_url = "https://max-api.maicoin.com"
    path = "/api/v2/members/me"
    nonce = int(time.time() * 1000)
    
    payload = {
        "nonce": nonce
    }
    
    payload_json = json.dumps(payload, separators=(',', ':'))
    encoded_payload = base64.b64encode(payload_json.encode('utf-8')).decode('utf-8')
    
    signature = hmac.new(
        secret_key.encode('utf-8'),
        encoded_payload.encode('utf-8'),
        hashlib.sha256
    ).hexdigest()
    
    headers = {
        "X-MAX-ACCESSKEY": access_key,
        "X-MAX-PAYLOAD": encoded_payload,
        "X-MAX-SIGNATURE": signature
    }
    
    try:
        response = requests.get(base_url + path, headers=headers)
        if response.status_code == 200:
            return response.json()
        else:
            return {"error": response.status_code, "message": response.text}
    except Exception as e:
        return {"error": "exception", "message": str(e)}

if __name__ == "__main__":
    with open("credentials/max_api.json", "r") as f:
        creds = json.load(f)
    
    result = get_max_balance(creds["access_key"], creds["secret_key"])
    print(json.dumps(result, indent=2, ensure_ascii=False))
