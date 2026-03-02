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
        "path": path,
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
        "X-MAX-SIGNATURE": signature,
        "User-Agent": "OpenClaw/1.0"
    }
    
    # Adding nonce to query string as well, just in case
    response = requests.get(f"{base_url}{path}?nonce={nonce}", headers=headers)
    return response.status_code, response.text

if __name__ == "__main__":
    with open("credentials/max_api.json", "r") as f:
        creds = json.load(f)
    status, msg = get_max_balance(creds["access_key"], creds["secret_key"])
    print(f"Status: {status}\nMessage: {msg}")
