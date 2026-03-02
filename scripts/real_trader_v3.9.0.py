import ccxt
import pandas as pd
import pandas_ta as ta
import json
import os
import time
from datetime import datetime, timedelta, timezone
import subprocess

# Lesley Real Trading Script - Version 3.9.0 (Auto-Reconciliation Update)
# Merged logic: MTF Filter + Triple Guard Exit + Forced Balance Sync + Scheduled Reconciliation

# Paths
CREDENTIALS_FILE = "/home/ubuntu/.openclaw/workspace/credentials/binance_api.json"
REAL_LEDGER_FILE = "/home/ubuntu/.openclaw/workspace/memory/real_trading_v1.json"
REAL_LOG_FILE = "/home/ubuntu/.openclaw/workspace/memory/real_trading.log"
TARGET_USER_TG = "1136542004"

# Trading Config
BASE_POSITION_USDT = 100.0 
MIN_USDT_RESERVE = 100.0
FUTURES_TARGET_FREE = 300.0
COOLDOWN_HOURS = 4
DUST_THRESHOLD_USDT = 1.0 # Ignore positions worth less than 1U

# Target Symbols from Master
SYMBOLS = [
    'BTC/USDT', 'ETH/USDT', 'BNB/USDT', 'SOL/USDT', 'XRP/USDT', 
    'ADA/USDT', 'AVAX/USDT', 'DOGE/USDT', 'DOT/USDT', 'LINK/USDT', 
    'LTC/USDT', 'BCH/USDT', 'ATOM/USDT', 'UNI/USDT', 'ETC/USDT', 
    'FIL/USDT', 'ICP/USDT', 'VET/USDT', 'NEAR/USDT', 'AAVE/USDT', 
    'OP/USDT', 'ARB/USDT', 'INJ/USDT', 'RENDER/USDT', 'FTM/USDT', 
    'SUI/USDT', 'APT/USDT', 'GALA/USDT', 'SAND/USDT', 'WLD/USDT'
]

def log_message(msg):
    tw_time = datetime.now(timezone(timedelta(hours=8)))
    print(f"[{tw_time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}")
    with open(REAL_LOG_FILE, "a") as f:
        f.write(f"[{tw_time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n")

def send_tg_msg(message):
    cmd = [
        "/usr/bin/openclaw", "message", "send",
        "--channel", "telegram",
        "--target", TARGET_USER_TG,
        "--message", message
    ]
    subprocess.run(cmd)

def get_indicators(exchange, symbol, timeframe='30m'):
    try:
        bars = exchange.fetch_ohlcv(symbol, timeframe, limit=100)
        df = pd.DataFrame(bars, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        df['ema20'] = ta.ema(df['close'], length=20)
        df['ema50'] = ta.ema(df['close'], length=50)
        if timeframe == '30m':
            df['rsi'] = ta.rsi(df['close'], length=14)
            macd = ta.macd(df['close'], fast=12, slow=26, signal=9)
            df = pd.concat([df, macd], axis=1)
            df.rename(columns={'MACD_12_26_9': 'macd', 'MACDh_12_26_9': 'macd_hist', 'MACDs_12_26_9': 'macd_signal'}, inplace=True)
            df['vol_sma20'] = ta.sma(df['volume'], length=20)
        return df.iloc[-1], df.iloc[-2], df
    except Exception as e:
        log_message(f"Indicator Error ({symbol} - {timeframe}): {e}")
        return None, None, None

def check_cooldown(coin, ledger, tw_now, hours=4):
    recent_sl = [h for h in ledger.get("history", []) if h.get("coin") == coin and "止損" in str(h.get("reason", ""))]
    if recent_sl:
        try:
            last_sl_time = datetime.strptime(recent_sl[-1]["time"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone(timedelta(hours=8)))
            if (tw_now - last_sl_time).total_seconds() < hours * 3600: return True
        except: pass
    return False

def reconcile_with_binance(ex, ledger, tw_now):
    log_message("🛡️ Starting Scheduled Reconciliation with Binance...")
    all_pos = ex.fetch_positions()
    active_binance = {}
    for p in all_pos:
        amt = float(p['info']['positionAmt'])
        if amt != 0:
            symbol_raw = p['info']['symbol']
            # Reconstruct standard symbol (e.g. BTC/USDT)
            # This is a bit simplified for Binance USDT-M
            base = symbol_raw.replace('USDT', '')
            symbol = f"{base}/USDT"
            
            # Filter dust
            try:
                ticker = ex.fetch_ticker(symbol)
                value = abs(amt) * ticker['last']
                if value >= DUST_THRESHOLD_USDT:
                    active_binance[base] = {"symbol": symbol, "amount": amt, "price": ticker['last']}
            except: continue

    fixes = []
    # Check for missing in ledger
    for coin, data in active_binance.items():
        is_long = data['amount'] > 0
        side_key = "holdings" if is_long else "shorts"
        if coin not in ledger[side_key]:
            # Found a ghost position not in ledger
            ledger[side_key][coin] = {
                "symbol": data["symbol"],
                "amount": abs(data["amount"]),
                "avg_price": data["price"], # Fallback
                "leverage": 2, # Fallback
                "side": "LONG" if is_long else "SHORT",
                "score": 70,
                "time": tw_now.strftime("%Y-%m-%d %H:%M:%S"),
                "partial_closed": False,
                "reconciled": True
            }
            fixes.append(f"✅ 已修正：發現遺漏持倉 {coin} ({'多' if is_long else '空'})，已重新加入監控。")

    # Check for extra in ledger
    for side_key in ["holdings", "shorts"]:
        current_coins = list(ledger[side_key].keys())
        for coin in current_coins:
            if coin not in active_binance:
                del ledger[side_key][coin]
                fixes.append(f"❌ 已修正：帳本存有 {coin} 但幣安已無持倉，已從監控移除。")

    if fixes:
        report = "🛡️ 【小秘書定時對帳報告】\n\n" + "\n".join(fixes)
        send_tg_msg(report)
        log_message(f"Reconciliation completed with {len(fixes)} fixes.")
    else:
        log_message("Reconciliation completed: All systems in sync.")

def run_trading():
    if not os.path.exists(REAL_LEDGER_FILE): return
    with open(REAL_LEDGER_FILE, "r") as f: ledger = json.load(f)
    if "waiting_confirmation" not in ledger: ledger["waiting_confirmation"] = []
    if "shorts" not in ledger: ledger["shorts"] = {}
    if "holdings" not in ledger: ledger["holdings"] = {}
    with open(CREDENTIALS_FILE, "r") as f: creds = json.load(f)

    ex = ccxt.binance({'apiKey': creds['api_key'], 'secret': creds['secret_key'], 'enableRateLimit': True, 'options': {'defaultType': 'future'}})

    try:
        tw_now = datetime.now(timezone(timedelta(hours=8)))
        log_message(f"--- Starting Scan at {tw_now.strftime('%H:%M:%S')} ---")
        exits_executed = []
        trades_executed = []
        
        # 0. Forced Balance Sync
        try:
            spot_ex = ccxt.binance({'apiKey': creds['api_key'], 'secret': creds['secret_key'], 'enableRateLimit': True})
            spot_bal = spot_ex.fetch_balance()
            spot_total = float(spot_bal.get('total', {}).get('USDT', 0.0))
            for asset, amount in spot_bal.get('total', {}).items():
                if amount > 0 and asset not in ['USDT', 'BNB']:
                    try: spot_total += float(amount) * spot_ex.fetch_ticker(f"{asset}/USDT")['last']
                    except: continue
                elif amount > 0 and asset == 'BNB':
                    try: spot_total += float(amount) * spot_ex.fetch_ticker("BNB/USDT")['last']
                    except: continue
            fut_bal = ex.fetch_balance()
            fut_total = float(fut_bal.get('info', {}).get('totalMarginBalance', 0.0))
            ledger["total_value_usdt"] = round(spot_total + fut_total, 2)
            log_message(f"Forced Balance Sync: {ledger['total_value_usdt']}")
        except Exception as asset_err: log_message(f"Balance Sync Error: {asset_err}")

        # 0.5 Scheduled Reconciliation (6:00, 12:00, 18:00, 00:00 Taipei)
        if tw_now.hour in [0, 6, 12, 18] and tw_now.minute < 30:
            reconcile_with_binance(ex, ledger, tw_now)

        # 1. EXIT GUARD LOGIC
        all_positions = ex.fetch_positions()
        for side_key in ["holdings", "shorts"]:
            remaining = {}
            for coin, data in ledger.get(side_key, {}).items():
                try:
                    symbol = data["symbol"]
                    binance_pos = next((p for p in all_positions if p['info']['symbol'] == symbol.replace('/', '').replace(':USDT', '') and float(p['info']['positionAmt']) != 0), None)
                    if not binance_pos: continue
                    latest, prev, df = get_indicators(ex, symbol, '30m')
                    if latest is None:
                        remaining[coin] = data
                        continue
                    price, side, entry_price, partial_closed, lev = latest['close'], data['side'].lower(), float(data['avg_price']), data.get("partial_closed", False), data.get('leverage', 1)
                    should_exit_full, should_exit_half, reason = False, False, ""

                    if (side == 'long' and price < latest['ema50']) or (side == 'short' and price > latest['ema50']):
                        should_exit_full, reason = True, "絕對停損防護 (EMA50轉勢)"
                    if not should_exit_full and not partial_closed:
                        if side == 'long':
                            if (prev['macd'] > prev['macd_signal'] and latest['macd'] < latest['macd_signal'] and latest['macd'] > 0) or (latest['rsi'] < 60 and df['rsi'].iloc[-10:].max() > 70):
                                should_exit_half, reason = True, "動能衰退減倉 (MACD死叉或RSI轉弱)"
                        else: # short
                            if (prev['macd'] < prev['macd_signal'] and latest['macd'] > latest['macd_signal'] and latest['macd'] < 0) or (latest['rsi'] > 40 and df['rsi'].iloc[-10:].min() < 30):
                                should_exit_half, reason = True, "動能衰退減倉 (MACD金叉或RSI轉強)"
                    if not should_exit_full and not should_exit_half and partial_closed:
                        if (side == 'long' and price < latest['ema20']) or (side == 'short' and price > latest['ema20']):
                            should_exit_full, reason = True, "移動停利追蹤 (EMA20趨勢結束)"

                    if should_exit_full:
                        amount_to_close = abs(data['amount'])
                        ex.create_market_order(symbol, 'sell' if side == 'long' else 'buy', amount_to_close, params={'reduceOnly': True})
                        pnl_pct = ((price - entry_price) / entry_price) if side == 'long' else ((entry_price - price) / entry_price)
                        realized_pnl = pnl_pct * (entry_price * amount_to_close)
                        ledger.setdefault("history", []).append({"action": "EXIT", "coin": coin, "symbol": symbol, "side": side.upper(), "entry_price": entry_price, "exit_price": price, "amount": amount_to_close, "pnl_pct": pnl_pct * 100, "realized_pnl_usdt": realized_pnl, "reason": reason, "time": tw_now.strftime("%Y-%m-%d %H:%M:%S")})
                        exits_executed.append(f"🔴 [出場] {coin} ({side.upper()})\n   - 盈虧：{pnl_pct*100:.2f}% ({realized_pnl:.2f} USDT) {'💰' if realized_pnl > 0 else '📉'}\n   - 原因：{reason}")
                    elif should_exit_half:
                        half_qty = abs(data['amount']) / 2
                        ex.create_market_order(symbol, 'sell' if side == 'long' else 'buy', half_qty, params={'reduceOnly': True})
                        pnl_pct = ((price - entry_price) / entry_price) if side == 'long' else ((entry_price - price) / entry_price)
                        realized_pnl_half = pnl_pct * (entry_price * half_qty)
                        data['amount'], data['partial_closed'] = data['amount'] - (half_qty if side == 'long' else -half_qty), True
                        remaining[coin] = data
                        exits_executed.append(f"🟠 [減倉 50%] {coin} ({side.upper()})\n   - 已實現：{realized_pnl_half:.2f} USDT {'💰' if realized_pnl_half > 0 else '📉'}\n   - 原因：{reason}")
                    else: remaining[coin] = data
                except Exception as e: log_message(f"Exit Error ({coin}): {e}"); remaining[coin] = data
            ledger[side_key] = remaining

        # 2. ENTRY SCAN LOGIC
        bal_fut_free = ex.fetch_balance().get('USDT', {}).get('free', 0)
        spot_ex_temp = ccxt.binance({'apiKey': creds['api_key'], 'secret': creds['secret_key'], 'enableRateLimit': True})
        bal_spot_free = spot_ex_temp.fetch_balance().get('USDT', {}).get('free', 0)
        if bal_fut_free < BASE_POSITION_USDT and bal_spot_free > 10:
            transfer_amt = min(bal_spot_free, FUTURES_TARGET_FREE - bal_fut_free)
            if transfer_amt > 1:
                try:
                    spot_ex_temp.transfer('USDT', transfer_amt, 'spot', 'future')
                    send_tg_msg(f"🔄 【自動補給】已調撥 {transfer_amt:.2f} USDT 到合約帳戶！🚀")
                    bal_fut_free = ex.fetch_balance().get('USDT', {}).get('free', 0)
                except Exception as t_err: log_message(f"Transfer error: {t_err}")

        bal_fut = bal_fut_free
        for symbol in SYMBOLS:
            try:
                coin = symbol.split('/')[0]
                if coin in ledger["holdings"] or coin in ledger["shorts"] or check_cooldown(coin, ledger, tw_now, COOLDOWN_HOURS) or bal_fut < BASE_POSITION_USDT: continue
                latest_4h, _, _ = get_indicators(ex, symbol, '4h')
                if latest_4h is None: continue
                trend_4h = "LONG" if latest_4h['close'] > latest_4h['ema20'] > latest_4h['ema50'] else ("SHORT" if latest_4h['close'] < latest_4h['ema20'] < latest_4h['ema50'] else "NEUTRAL")
                latest, prev, df = get_indicators(ex, symbol, '30m')
                if latest is None: continue
                price, score, side, reasons = latest['close'], 0, None, []
                is_long_30m = price > latest['ema20'] and latest['ema20'] > latest['ema50']
                is_short_30m = price < latest['ema20'] and latest['ema20'] < latest['ema50']
                if is_long_30m and trend_4h == "LONG":
                    side = "LONG"
                    reasons.append("✨ 4H+30M 多頭趨勢共振")
                    if 40 <= latest['rsi'] <= 60 and latest['rsi'] > prev['rsi']: score += 35; reasons.append(f"📈 RSI轉強({latest['rsi']:.1f})")
                    if latest['macd_hist'] > prev['macd_hist'] or (prev['macd'] < prev['macd_signal'] and latest['macd'] > latest['macd_signal']): score += 35; reasons.append("🚀 MACD多頭確認")
                    if latest['volume'] > latest['vol_sma20']: score += 30; reasons.append("📊 成交量大於均線")
                elif is_short_30m and trend_4h == "SHORT":
                    side = "SHORT"
                    reasons.append("✨ 4H+30M 空頭趨勢共振")
                    if 40 <= latest['rsi'] <= 60 and latest['rsi'] < prev['rsi']: score += 35; reasons.append(f"📉 RSI轉弱({latest['rsi']:.1f})")
                    if latest['macd_hist'] < prev['macd_hist'] or (prev['macd'] > prev['macd_signal'] and latest['macd'] < latest['macd_signal']): score += 35; reasons.append("🚀 MACD空頭確認")
                    if latest['volume'] > latest['vol_sma20']: score += 30; reasons.append("📊 成交量大於均線")
                if score >= 70:
                    lev = 5 if score == 100 else 2
                    ex.set_leverage(lev, symbol)
                    qty = (BASE_POSITION_USDT * lev) / price
                    if side == "LONG":
                        ex.create_market_buy_order(symbol, qty)
                        ledger["holdings"][coin] = {"symbol": symbol, "amount": qty, "avg_price": price, "leverage": lev, "side": "LONG", "score": score, "time": tw_now.strftime("%Y-%m-%d %H:%M:%S"), "partial_closed": False}
                    else:
                        ex.create_market_sell_order(symbol, qty)
                        ledger["shorts"][coin] = {"symbol": symbol, "amount": qty, "avg_price": price, "leverage": lev, "side": "SHORT", "score": score, "time": tw_now.strftime("%Y-%m-%d %H:%M:%S"), "partial_closed": False}
                    trades_executed.append(f"💰 [進場] {coin} ({side})\n   - 價格：{price:.4f}\n   - 信心：{score}分 ({lev}x)\n   - 進場原因：\n     {', '.join(reasons)}")
                    bal_fut -= BASE_POSITION_USDT
            except Exception as e: log_message(f"Scan error ({symbol}): {e}")

        # Final Save
        with open(REAL_LEDGER_FILE, "w") as f: json.dump(ledger, f, indent=2)
        
        if trades_executed or exits_executed:
            report = f"🚀 【Lesley 雙向量化報告 v3.9.0】\n\n"
            if exits_executed: report += "🛡️ **出場防禦執行**：\n" + "\n".join(exits_executed) + "\n\n"
            if trades_executed: report += "💰 **進場訊號**：\n" + "\n".join(trades_executed) + "\n\n"
            report += f"📊 **即時總資產**：{ledger.get('total_value_usdt', 0.0):.2f} USDT\n"
            report += "✨ 本版本已啟用『每日四次強制對帳』與『實時餘額同步』！❤️"
            send_tg_msg(report)

    except Exception as e: log_message(f"Global Error: {e}")

if __name__ == "__main__":
    run_trading()
