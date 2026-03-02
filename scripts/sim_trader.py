import ccxt
import pandas as pd
import pandas_ta as ta
import json
import os
import time
from datetime import datetime, timedelta, timezone
import subprocess

# 設定檔案路徑
LEDGER_FILE = "/home/ubuntu/.openclaw/workspace/memory/sim_trading_v2.json"
LOG_FILE = "/home/ubuntu/.openclaw/workspace/memory/sim_trading.log"
TARGET_USER_TG = "1136542004"

# 交易配置
MAX_LEVERAGE = 5  # 最高槓桿倍數
BASE_POSITION_USDT = 100.0 # 基礎保證金 (每次出手本金)

def log_message(msg):
    # 使用台灣時間 (UTC+8) 記錄日誌
    tw_time = datetime.now(timezone.utc) + timedelta(hours=8)
    with open(LOG_FILE, "a") as f:
        f.write(f"[{tw_time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n")

def send_alert(message):
    cmd = [
        "/usr/bin/openclaw", "message", "send",
        "--channel", "telegram",
        "--target", TARGET_USER_TG,
        "--message", message
    ]
    subprocess.run(cmd)

def get_indicators(exchange, symbol):
    try:
        ohlcv = exchange.fetch_ohlcv(symbol, timeframe='1h', limit=50)
        df = pd.DataFrame(ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        df['RSI'] = ta.rsi(df['close'], length=14)
        macd = ta.macd(df['close'])
        if macd is None: return None, None
        df = pd.concat([df, macd], axis=1)
        return df.iloc[-1], df.iloc[-2]
    except Exception as e:
        # log_message(f"Indicator error for {symbol}: {e}")
        return None, None

def run_simulation():
    trades_made = []
    if not os.path.exists(LEDGER_FILE):
        log_message("Ledger file not found.")
        return
    with open(LEDGER_FILE, "r") as f:
        ledger = json.load(f)
    if "shorts" not in ledger:
        ledger["shorts"] = {}

    try:
        exchange = ccxt.binance()
        tickers = exchange.fetch_tickers()
        all_usdt_pairs = [symbol for symbol in tickers if symbol.endswith('/USDT') and 'UP' not in symbol and 'DOWN' not in symbol]
        sorted_pairs = sorted(all_usdt_pairs, key=lambda x: tickers[x].get('quoteVolume', 0), reverse=True)
        top_20_symbols = sorted_pairs[:20]
        
        tw_now = datetime.now(timezone.utc) + timedelta(hours=8)
        log_message(f"Starting simulation run for {len(top_20_symbols)} symbols...")
        
        for symbol in top_20_symbols:
            coin = symbol.split('/')[0]
            if symbol not in tickers: continue
            price = float(tickers[symbol]['last'])
            
            # 獲取指標
            latest, prev = get_indicators(exchange, symbol)
            if latest is None or prev is None: continue
            
            # 檢查指標欄位
            m = latest.get('MACD_12_26_9')
            s = latest.get('MACDs_12_26_9')
            pm = prev.get('MACD_12_26_9')
            ps = prev.get('MACDs_12_26_9')
            rsi = latest.get('RSI')

            if any(pd.isna(x) for x in [m, s, pm, ps, rsi]):
                continue

            # --- 核心交易邏輯 ---
            
            # 1. 檢查是否要開倉 (多或空)
            if coin not in ledger["holdings"] and coin not in ledger["shorts"] and ledger["cash_usdt"] > BASE_POSITION_USDT:
                
                # 判斷信心程度 (簡單邏輯：RSI 越極端信心越高)
                confidence = 1.0 # 預設倍率
                if rsi < 25 or rsi > 75: confidence = 5.0
                elif rsi < 35 or rsi > 65: confidence = 3.0
                else: confidence = 1.0
                
                lev = int(confidence) # 最終使用的槓桿

                # 買入訊號
                macd_gold_cross = (pm < ps) and (m > s)
                rsi_oversold = rsi < 30

                # 做空訊號
                macd_death_cross = (pm > ps) and (m < s)
                rsi_overbought = rsi > 70

                if rsi_oversold or macd_gold_cross:
                    # 做多 (LONG)
                    ledger["cash_usdt"] -= BASE_POSITION_USDT
                    amount = (BASE_POSITION_USDT * lev) / price
                    ledger["holdings"][coin] = {"amount": amount, "avg_price": price, "margin": BASE_POSITION_USDT, "leverage": lev}
                    reason = f"信心倍率 {lev}x (RSI: {rsi:.2f})"
                    history_entry = {
                        "time": tw_now.strftime("%Y-%m-%d %H:%M:%S"),
                        "action": "BUY", "symbol": symbol, "amount": amount, "price": price,
                        "reason": f"【做多】{reason}"
                    }
                    ledger["history"].append(history_entry)
                    trades_made.append(f"🟢 {history_entry['action']} {symbol} ({lev}x)\n本金: {BASE_POSITION_USDT} USDT\n價格: {price}\n原因: {history_entry['reason']}")
                    log_message(f"Sim LONG {lev}x: {symbol} at {price}")

                elif rsi_overbought or macd_death_cross:
                    # 做空 (SHORT)
                    ledger["cash_usdt"] -= BASE_POSITION_USDT
                    amount = (BASE_POSITION_USDT * lev) / price
                    ledger["shorts"][coin] = {"amount": amount, "entry_price": price, "margin": BASE_POSITION_USDT, "leverage": lev}
                    reason = f"信心倍率 {lev}x (RSI: {rsi:.2f})"
                    history_entry = {
                        "time": tw_now.strftime("%Y-%m-%d %H:%M:%S"),
                        "action": "SHORT", "symbol": symbol, "amount": amount, "price": price,
                        "reason": f"【做空】{reason}"
                    }
                    ledger["history"].append(history_entry)
                    trades_made.append(f"🔴 {history_entry['action']} {symbol} ({lev}x)\n本金: {BASE_POSITION_USDT} USDT\n價格: {price}\n原因: {history_entry['reason']}")
                    log_message(f"Sim SHORT {lev}x: {symbol} at {price}")

            # 2. 檢查多單平倉 (止盈止損，考慮槓桿)
            elif coin in ledger["holdings"]:
                hold_info = ledger["holdings"][coin]
                margin = hold_info.get("margin", 100.0)
                leverage = hold_info.get("leverage", 1)
                raw_p_pct = (price - hold_info["avg_price"]) / hold_info["avg_price"]
                lev_p_pct = raw_p_pct * leverage
                
                if lev_p_pct > 0.15 or lev_p_pct < -0.075: 
                    profit_usdt = margin * lev_p_pct
                    ledger["cash_usdt"] += (margin + profit_usdt)
                    del ledger["holdings"][coin]
                    history_entry = {
                        "time": tw_now.strftime("%Y-%m-%d %H:%M:%S"),
                        "action": "SELL", "symbol": symbol, "amount": hold_info["amount"], "price": price,
                        "reason": f"多單平倉({leverage}x)。槓桿獲利: {lev_p_pct*100:.2f}%"
                    }
                    ledger["history"].append(history_entry)
                    trades_made.append(f"⚪️ {history_entry['action']} {symbol}\n本金: {margin} USDT\n價格: {price}\n盈虧: {lev_p_pct*100:.2f}%\n原因: {history_entry['reason']}")

            # 3. 檢查空單平倉
            elif coin in ledger["shorts"]:
                short_info = ledger["shorts"][coin]
                margin = short_info.get("margin", 100.0)
                leverage = short_info.get("leverage", 1)
                raw_p_pct = (short_info["entry_price"] - price) / short_info["entry_price"]
                lev_p_pct = raw_p_pct * leverage
                
                if lev_p_pct > 0.15 or lev_p_pct < -0.075:
                    profit_usdt = margin * lev_p_pct
                    ledger["cash_usdt"] += (margin + profit_usdt)
                    del ledger["shorts"][coin]
                    history_entry = {
                        "time": tw_now.strftime("%Y-%m-%d %H:%M:%S"),
                        "action": "COVER", "symbol": symbol, "amount": short_info["amount"], "price": price,
                        "reason": f"空單平倉({leverage}x)。槓桿獲利: {lev_p_pct*100:.2f}%"
                    }
                    ledger["history"].append(history_entry)
                    trades_made.append(f"🔵 {history_entry['action']} {symbol}\n本金: {margin} USDT\n價格: {price}\n盈虧: {lev_p_pct*100:.2f}%\n原因: {history_entry['reason']}")

        # 更新總資產
        current_total_value = ledger["cash_usdt"]
        for coin, info in ledger["holdings"].items():
            pair = f"{coin}/USDT"
            if pair in tickers:
                raw_p = (float(tickers[pair]["last"]) - info["avg_price"]) / info["avg_price"]
                current_total_value += info.get("margin", 100.0) * (1 + raw_p * info.get("leverage", 1))
        for coin, info in ledger["shorts"].items():
            pair = f"{coin}/USDT"
            if pair in tickers:
                raw_p = (info["entry_price"] - float(tickers[pair]["last"])) / info["entry_price"]
                current_total_value += info.get("margin", 100.0) * (1 + raw_p * info.get("leverage", 1))

        ledger["total_value_usdt"] = current_total_value
        ledger["last_update"] = tw_now.strftime("%Y-%m-%d %H:%M:%S")
        with open(LEDGER_FILE, "w") as f:
            json.dump(ledger, f, indent=2)

        if trades_made:
            full_msg = "🤖 理財模擬交易報告 (自信槓桿模式 🧠)\n\n" + "\n\n".join(trades_made) + f"\n\n目前總資產: {current_total_value:.2f} USDT"
            send_alert(full_msg)
        
        log_message(f"Simulation run complete. Total Value: {current_total_value:.2f} USDT")
            
    except Exception as e:
        import traceback
        log_message(f"Error in simulation: {e}\n{traceback.format_exc()}")

if __name__ == "__main__":
    run_simulation()
