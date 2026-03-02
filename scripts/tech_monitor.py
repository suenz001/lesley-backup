import ccxt
import pandas as pd
import pandas_ta as ta
import json
import os
import subprocess
from datetime import datetime

# 配置區
SYMBOLS = ['BTC/USDT', 'ADA/USDT']
TARGET_USER = "Ue9a39de04b2bdbc0949f64313a350ab9"
STATE_FILE = "/home/ubuntu/.openclaw/workspace/memory/tech_alert_state_multi.json"

def get_analysis(symbol):
    try:
        exchange = ccxt.binance()
        ohlcv = exchange.fetch_ohlcv(symbol, timeframe='1h', limit=50)
        df = pd.DataFrame(ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        
        # 指標計算
        df['RSI'] = ta.rsi(df['close'], length=14)
        macd = ta.macd(df['close'])
        df = pd.concat([df, macd], axis=1)
        
        latest = df.iloc[-1]
        prev = df.iloc[-2]
        
        # 買點判斷邏輯
        rsi_buy = latest['RSI'] < 30
        macd_cross = (prev['MACD_12_26_9'] < prev['MACDs_12_26_9']) and (latest['MACD_12_26_9'] > latest['MACDs_12_26_9'])
        
        return {
            "symbol": symbol,
            "price": latest['close'],
            "rsi": latest['RSI'],
            "rsi_buy": rsi_buy,
            "macd_cross": macd_cross
        }
    except Exception as e:
        print(f"Error analyzing {symbol}: {e}")
        return None

def send_alert(message):
    cmd = ["/usr/bin/openclaw", "message", "send", "--channel", "line", "--target", TARGET_USER, "--message", message]
    subprocess.run(cmd)

def main():
    # 讀取上次狀態
    try:
        with open(STATE_FILE, "r") as f:
            full_state = json.load(f)
    except:
        full_state = {}

    alerts = []
    for symbol in SYMBOLS:
        analysis = get_analysis(symbol)
        if not analysis:
            continue

        is_buy_point = analysis['rsi_buy'] or analysis['macd_cross']
        last_notified = full_state.get(symbol, {}).get("notified", False)

        if is_buy_point and not last_notified:
            reason = "RSI 超賣" if analysis['rsi_buy'] else "MACD 低位金叉"
            alerts.append(f"🎯 {symbol} 買點出現！\n價格: {analysis['price']}\n原因: {reason}\nRSI: {analysis['rsi']:.2f}")
            full_state[symbol] = {"notified": True}
        elif not is_buy_point:
            full_state[symbol] = {"notified": False}

    if alerts:
        full_msg = "主人！您的建倉標的有新動態囉！❤️💼\n\n" + "\n\n".join(alerts) + "\n\n小秘書會繼續幫您守候！✨"
        send_alert(full_msg)

    with open(STATE_FILE, "w") as f:
        json.dump(full_state, f)

if __name__ == "__main__":
    main()
