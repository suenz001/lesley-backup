import requests
import json
import os
import subprocess

# 配置區
THRESHOLDS = {
    "btcusdt": 60000.0,
    "adatwd": 8.0,
    "usdttwd": 31.2
}
TARGET_USER = "Ue9a39de04b2bdbc0949f64313a350ab9"
STATE_FILE = "/home/ubuntu/.openclaw/workspace/memory/price_alert_state.json"

def get_prices():
    try:
        response = requests.get("https://max-api.maicoin.com/api/v2/tickers")
        if response.status_code == 200:
            return response.json()
    except Exception as e:
        print(f"Error fetching prices: {e}")
    return None

def send_alert(message):
    cmd = [
        "/usr/bin/openclaw", "message", "send",
        "--channel", "line",
        "--target", TARGET_USER,
        "--message", message
    ]
    subprocess.run(cmd)

def main():
    data = get_prices()
    if not data:
        return

    # 讀取上次狀態避免洗板
    try:
        with open(STATE_FILE, "r") as f:
            last_state = json.load(f)
    except:
        last_state = {}

    current_state = {}
    alerts = []

    for pair, threshold in THRESHOLDS.items():
        if pair in data:
            current_price = float(data[pair]["last"])
            if current_price < threshold:
                current_state[pair] = True
                # 如果上次沒報過，才報警
                if not last_state.get(pair):
                    alerts.append(f"🚨 {pair.upper()} 跌破囉！\n目前價格: {current_price}\n設定門檻: {threshold}")
            else:
                current_state[pair] = False

    if alerts:
        full_msg = "主人！小秘書監控到行情變動囉！❤️💼\n\n" + "\n\n".join(alerts)
        send_alert(full_msg)

    # 儲存狀態
    with open(STATE_FILE, "w") as f:
        json.dump(current_state, f)

if __name__ == "__main__":
    main()
