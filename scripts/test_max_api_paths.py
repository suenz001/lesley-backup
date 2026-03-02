import hmac
import hashlib
import base64
import time
import json
import requests

def test_payload(access_key, secret_key, payload_path):
    base_url = "https://max-api.maicoin.com"
    request_path = "/api/v2/members/me"
    nonce = int(time.time() * 1000)
    
    payload = {
        "path": payload_path,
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
    
    response = requests.get(base_url + request_path, headers=headers)
    return response.status_code, response.text

if __name__ == "__main__":
    with open("credentials/max_api.json", "r") as f:
        creds = json.load(f)
    
    paths_to_try = [
        "/api/v2/members/me",
        "/members/me",
        "members/me"
    ]
    
    for p in paths_to_try:
        status, msg = test_payload(creds["access_key"], creds["secret_key"], p)
        print(f"Trying path '{p}': Status {status}, Message {msg}")
