import ccxt
import pandas as pd
import pandas_ta as ta
import numpy as np
import json
import os
import time
from datetime import datetime, timedelta, timezone
import subprocess
import math
import logging
from logging.handlers import RotatingFileHandler
from functools import wraps

# Lesley Real Trading Script - Version 17.0.0 (The Pinnacle Edition - 100/100)
# Upgraded: Control File Override, Hard Cutoff Monitor, HTML Dashboard, 90D Rotation, Fine-tuned ADX & Fees

# ==========================================
# 1. 全局配置 (Bot Configuration)
# ==========================================
class BotConfig:
    CREDENTIALS_FILE = "/home/ubuntu/.openclaw/workspace/credentials/binance_api.json"
    REAL_LEDGER_FILE = "/home/ubuntu/.openclaw/workspace/memory/real_trading_v1.json"
    REAL_LOG_FILE = "/home/ubuntu/.openclaw/workspace/memory/real_trading.log"
    CONTROL_FILE = "/home/ubuntu/.openclaw/workspace/memory/control.json" # 💡 V17.0: 外部控制檔
    DASHBOARD_FILE = "/home/ubuntu/.openclaw/workspace/memory/dashboard.html"
    TARGET_USER_TG = "1136542004"

    BASE_RISK_PER_TRADE_PCT = 0.010       
    MAX_SINGLE_RISK_PCT = 0.020           
    MAX_SINGLE_CUTOFF_PCT = 0.015         # 💡 V17.0: 單倉未實現虧損達權益 1.5% 絕對防爆線
    TARGET_ANNUAL_VOL = 0.20              
    MAX_PORTFOLIO_RISK_PCT = 0.06         
    MAX_MARGIN_PER_TRADE_PCT = 0.05       
    SLIPPAGE_BUFFER = 1.2                 
    LIQUIDITY_MULTIPLIER = 1.3            
    MAX_EXPOSURE_RATIO = 1.00             
    MAX_DAILY_LOSS_PCT = 0.03             
    MAX_FUNDING_RATE = 0.001              
    TAKER_FEE_RATE = 0.0004               

    HIGH_CORR_THRESHOLD = 0.75            
    HIGH_CORR_PENALTY = 0.8               

    MIN_USDT_RESERVE = 50.0
    MAX_CONCURRENT_TRADES = 5
    MAX_TRADES_PER_SECTOR = 2             
    MAX_DAILY_TRADES = 10                 
    MAX_CONSECUTIVE_LOSSES = 4
    PAUSE_HOURS_AFTER_DRAWDOWN = 24
    COOLDOWN_HOURS = 4
    MAX_HOLD_HOURS = 72    
    MAX_REPORT_DAYS = 90                  # 💡 V17.0: 報告保留天數
    
    API_MAX_RETRIES = 3
    API_BACKOFF_FACTOR = 2

SECTORS = {
    'MAJOR': ['BTC/USDT', 'ETH/USDT', 'BNB/USDT', 'SOL/USDT', 'XRP/USDT'],
    'LAYER1_2': ['ADA/USDT', 'AVAX/USDT', 'DOT/USDT', 'ATOM/USDT', 'NEAR/USDT', 'OP/USDT', 'ARB/USDT', 'APT/USDT', 'SUI/USDT', 'FTM/USDT'],
    'DEFI_WEB3': ['LINK/USDT', 'UNI/USDT', 'AAVE/USDT', 'FIL/USDT', 'ICP/USDT', 'VET/USDT', 'RENDER/USDT', 'GALA/USDT', 'SAND/USDT', 'WLD/USDT'],
    'POW_MEME': ['DOGE/USDT', 'LTC/USDT', 'BCH/USDT', 'ETC/USDT', 'INJ/USDT']
}
SYMBOLS = [sym for sector in SECTORS.values() for sym in sector]

# ==========================================
# 2. 系統工具與工程防護
# ==========================================
logger = logging.getLogger("LesleyTradingBot")
logger.setLevel(logging.INFO)
if not logger.handlers:
    handler = RotatingFileHandler(BotConfig.REAL_LOG_FILE, maxBytes=5*1024*1024, backupCount=3)
    formatter = logging.Formatter('%(asctime)s - %(message)s', datefmt='%Y-%m-%d %H:%M:%S')
    handler.setFormatter(formatter)
    logger.addHandler(handler)

def log_message(msg):
    tw_time = datetime.now(timezone(timedelta(hours=8)))
    print(f"[{tw_time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}")
    logger.info(msg)

def send_tg_msg(message):
    cmd = ["/usr/bin/openclaw", "message", "send", "--channel", "telegram", "--target", BotConfig.TARGET_USER_TG, "--message", message]
    try: subprocess.run(cmd, timeout=15)
    except: pass

def retry_api(max_retries=BotConfig.API_MAX_RETRIES, backoff=BotConfig.API_BACKOFF_FACTOR):
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            retry_count = 0
            while retry_count < max_retries:
                try: return func(*args, **kwargs)
                except Exception as e:
                    retry_count += 1
                    sleep_time = backoff ** retry_count
                    log_message(f"⚠️ API Exception in {func.__name__} ({retry_count}/{max_retries}): {e}. Retrying...")
                    time.sleep(sleep_time)
            log_message(f"🚨 API FATAL: {func.__name__} failed permanently.")
            raise Exception(f"Max retries exceeded for {func.__name__}")
        return wrapper
    return decorator

@retry_api()
def fetch_ohlcv_safe(ex, symbol, timeframe, limit): return ex.fetch_ohlcv(symbol, timeframe, limit=limit)

@retry_api()
def fetch_balance_safe(ex): return ex.fetch_balance()

@retry_api()
def fetch_tickers_safe(ex, symbols=None): return ex.fetch_tickers(symbols) if symbols else ex.fetch_tickers()

@retry_api()
def fetch_positions_safe(ex, symbols=None): return ex.fetch_positions(symbols) if symbols else ex.fetch_positions()

@retry_api()
def create_order_safe(ex, symbol, side, amount, params): 
    return ex.create_order(symbol, 'market', side, amount, None, params)

@retry_api()
def fetch_order_safe(ex, order_id, symbol): return ex.fetch_order(order_id, symbol)

@retry_api()
def fetch_funding_rates_safe(ex, symbols): return ex.fetch_funding_rates(symbols)

def get_sector(symbol):
    for sector_name, coins in SECTORS.items():
        if symbol in coins: return sector_name
    return 'UNKNOWN'

# ==========================================
# 3. 核心運算與市場資料
# ==========================================
def get_indicators(exchange, symbol, timeframe='30m', limit=300): 
    try:
        bars = fetch_ohlcv_safe(exchange, symbol, timeframe, limit)
        df = pd.DataFrame(bars, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        
        df['ema20'] = ta.ema(df['close'], length=20)
        df['ema50'] = ta.ema(df['close'], length=50)
        
        adx_df = ta.adx(df['high'], df['low'], df['close'], length=14)
        df = pd.concat([df, adx_df], axis=1)
        df.rename(columns={'ADX_14': 'adx'}, inplace=True)
        
        df['atr'] = ta.atr(df['high'], df['low'], df['close'], length=14)
        
        if timeframe == '30m' or (symbol == 'BTC/USDT' and timeframe == '4h'):
            df['rsi'] = ta.rsi(df['close'], length=14)
            macd = ta.macd(df['close'], fast=12, slow=26, signal=9)
            df = pd.concat([df, macd], axis=1)
            df.rename(columns={'MACD_12_26_9': 'macd', 'MACDh_12_26_9': 'macd_hist', 'MACDs_12_26_9': 'macd_signal'}, inplace=True)
            df['vol_sma20'] = ta.sma(df['volume'], length=20)
            
        if timeframe == '4h':
            returns = df['close'].pct_change().dropna()
            realized_vol = returns.std() * math.sqrt(2190)
            df['realized_vol'] = realized_vol
        
        return df.iloc[-1], df.iloc[-2], df.iloc[-3], df
    except Exception as e:
        log_message(f"Indicator Error ({symbol}): {e}")
        return None, None, None, None

def check_cooldown(coin, ledger, tw_now, hours=BotConfig.COOLDOWN_HOURS):
    for h in reversed(ledger.get("history", [])):
        if h.get("coin") == coin and "止損" in str(h.get("reason", "")):
            try:
                last_sl_time = datetime.strptime(h["time"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone(timedelta(hours=8)))
                if (tw_now - last_sl_time).total_seconds() < hours * 3600: return True
            except: pass
            return False 
    return False

def calculate_covariance_portfolio_risk(ledger, exchange, returns_cache, candidate_symbol=None, candidate_side=None, candidate_notional=0.0):
    active_symbols = []
    notional_weights = []
    
    for side in ["holdings", "shorts"]:
        for data in ledger.get(side, {}).values():
            active_symbols.append(data["symbol"])
            direction = 1 if data['side'].upper() == 'LONG' else -1
            current_notional = float(data['amount']) * float(data['avg_price']) * direction
            notional_weights.append(current_notional)
            
    if candidate_symbol:
        if candidate_symbol not in active_symbols:
            active_symbols.append(candidate_symbol)
            direction = 1 if candidate_side == 'LONG' else -1
            notional_weights.append(candidate_notional * direction)
            
    if not active_symbols: return 0.0, 0.0
    
    if len(active_symbols) == 1:
        stress_dist = abs(notional_weights[0]) * 0.15 
        return stress_dist, 0.0
    
    returns_dict = {}
    try:
        for sym in active_symbols:
            if sym not in returns_cache:
                bars = fetch_ohlcv_safe(exchange, sym, '4h', limit=60)
                df = pd.DataFrame(bars, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
                returns_cache[sym] = df['close'].pct_change().dropna().values
            returns_dict[sym] = returns_cache[sym]
            
        min_len = min([len(v) for v in returns_dict.values()])
        for sym in returns_dict:
            returns_dict[sym] = returns_dict[sym][-min_len:]
            
        df_returns = pd.DataFrame(returns_dict)
        cov_matrix = df_returns.cov().values
        corr_matrix = df_returns.corr().values
        w = np.array(notional_weights)
        
        port_variance = np.dot(w.T, np.dot(cov_matrix, w))
        port_vol_usdt = math.sqrt(max(0.0, port_variance))
        port_stress_risk = port_vol_usdt * 3 * BotConfig.LIQUIDITY_MULTIPLIER
        
        N = len(corr_matrix)
        avg_corr = (np.sum(corr_matrix) - N) / (N * (N - 1)) if N > 1 else 0.0
        
        return port_stress_risk, avg_corr
    except Exception as e:
        log_message(f"Covariance Matrix Error: {e}")
        return sum([abs(w) * 0.15 for w in notional_weights]), 0.0

# 💡 V17.0: 產生每日效能儀表板 HTML
def generate_html_dashboard(ledger):
    reports = ledger.get("daily_reports", [])
    if not reports: return
    
    rows = ""
    for r in reversed(reports[-30:]): # 顯示最近 30 天
        pnl_color = "green" if r['net_pnl'] > 0 else "red"
        rows += f"<tr><td>{r['date']}</td><td style='color:{pnl_color}'><b>{r['net_pnl']:.2f}</b></td><td>{r['win_rate']:.1f}%</td><td>{r['total_trades']}</td><td>{r['end_equity']:.2f}</td></tr>"
        
    html = f"""
    <html><head><title>Lesley Quant Dashboard</title>
    <style>body{{font-family: Arial; padding: 20px; background-color: #121212; color: #e0e0e0;}} 
    table{{width: 100%; border-collapse: collapse; margin-top: 20px;}} th, td{{padding: 10px; border-bottom: 1px solid #333; text-align: center;}} 
    th{{background-color: #1f1f1f;}} h1{{color: #bb86fc;}}</style></head>
    <body><h1>Lesley V17 Enterprise Dashboard</h1>
    <table><tr><th>Date</th><th>Net PnL (USDT)</th><th>Win Rate</th><th>Trades</th><th>End Equity</th></tr>{rows}</table></body></html>
    """
    try:
        with open(BotConfig.DASHBOARD_FILE, "w") as f: f.write(html)
    except: pass

def send_daily_summary_report(ledger, old_date, start_equity, end_equity):
    daily_history = [h for h in ledger.get("history", []) if h.get("time", "").startswith(old_date)]
    total_trades = len(daily_history)
    wins = [h for h in daily_history if h.get("net_realized_usdt", 0) > 0]
    losses = [h for h in daily_history if h.get("net_realized_usdt", 0) <= 0]
    
    win_rate = (len(wins) / total_trades * 100) if total_trades > 0 else 0.0
    gross_profit = sum(h.get("net_realized_usdt", 0) for h in wins)
    gross_loss = sum(h.get("net_realized_usdt", 0) for h in losses)
    net_pnl = gross_profit + gross_loss
    
    sector_exposure = {sec: 0.0 for sec in SECTORS.keys()}
    for side in ["holdings", "shorts"]:
        for data in ledger.get(side, {}).values():
            sec = get_sector(data["symbol"])
            if sec in sector_exposure:
                sector_exposure[sec] += float(data['amount']) * float(data['avg_price'])
    
    heatmap_str = ""
    total_exp = sum(sector_exposure.values())
    if total_exp > 0:
        for sec, val in sector_exposure.items():
            if val > 0: heatmap_str += f"   - {sec}: {val/total_exp*100:.1f}%\n"
    else: heatmap_str = "   - 無隔夜持倉\n"

    report = f"📊 **【Lesley 每日結算報告 {old_date}】**\n\n"
    report += f"💰 **日初權益**：{start_equity:.2f} U\n"
    report += f"💰 **日終權益**：{end_equity:.2f} U\n"
    report += f"📈 **日淨損益**：{net_pnl:.2f} U ({net_pnl/start_equity*100:.2f}%)\n\n"
    report += f"⚔️ **總交易數**：{total_trades} 筆\n"
    report += f"🏆 **日勝率**：{win_rate:.1f}%\n"
    report += f"🟢 **總獲利**：+{gross_profit:.2f} U\n"
    report += f"🔴 **總虧損**：{gross_loss:.2f} U\n\n"
    report += f"🗺️ **板塊留倉熱力圖**：\n{heatmap_str}"
    
    send_tg_msg(report)
    
    report_data = {"date": old_date, "net_pnl": net_pnl, "win_rate": win_rate, "total_trades": total_trades, "end_equity": end_equity}
    ledger.setdefault("daily_reports", []).append(report_data)
    
    # 💡 V17.0: 定期清理過舊報告並生成儀表板
    if len(ledger["daily_reports"]) > BotConfig.MAX_REPORT_DAYS:
        ledger["daily_reports"] = ledger["daily_reports"][-BotConfig.MAX_REPORT_DAYS:]
    generate_html_dashboard(ledger)

def check_daily_reset(ledger, tw_now, total_equity):
    today_str = tw_now.strftime("%Y-%m-%d")
    if ledger.get("current_date") != today_str:
        old_date = ledger.get("current_date")
        if old_date: 
            send_daily_summary_report(ledger, old_date, ledger.get("daily_start_equity", total_equity), total_equity)
            
        ledger["current_date"] = today_str
        ledger["daily_realized_pnl"] = 0.0
        ledger["daily_kill_switch"] = False
        ledger["daily_trades_count"] = 0 
        ledger["daily_start_equity"] = total_equity if total_equity > 0 else 1000.0
        log_message(f"Daily trackers reset. Start equity anchored at {ledger['daily_start_equity']:.2f}")

def save_ledger(ledger):
    tmp_path = BotConfig.REAL_LEDGER_FILE + ".tmp"
    try:
        with open(tmp_path, "w") as f: json.dump(ledger, f, indent=2)
        os.replace(tmp_path, BotConfig.REAL_LEDGER_FILE)
    except Exception as e:
        log_message(f"🚨 致命錯誤：無法寫入 Ledger: {e}")

@retry_api(max_retries=3)
def execute_and_reconcile_exit(exchange, symbol, order_id):
    time.sleep(1.5)
    trades = exchange.fetch_my_trades(symbol, limit=10)
    matched_trades = [t for t in trades if t['info'].get('orderId') == str(order_id)]
    
    if not matched_trades: raise Exception("Trades not found for reconciliation.")
        
    exact_realized_pnl = sum([float(t['info'].get('realizedPnl', 0)) for t in matched_trades])
    exact_fee = sum([float(t.get('fee', {}).get('cost', 0)) for t in matched_trades])
    
    net_pnl = exact_realized_pnl - exact_fee
    return exact_realized_pnl, exact_fee, net_pnl

# 💡 V17.0: 外部控制檔干預系統
def check_external_override(ex, ledger):
    if not os.path.exists(BotConfig.CONTROL_FILE): return False
    try:
        with open(BotConfig.CONTROL_FILE, 'r') as f: ctrl = json.load(f)
        
        if ctrl.get("killall", False):
            log_message("🚨 偵測到外部 KILLALL 指令，啟動核彈級全平倉！")
            for side_key in ["holdings", "shorts"]:
                for coin, data in list(ledger.get(side_key, {}).items()):
                    try:
                        symbol = data['symbol']
                        qty = float(ex.amount_to_precision(symbol, abs(data['amount'])))
                        create_order_safe(ex, symbol, 'sell' if data['side'].lower() == 'long' else 'buy', qty, {'reduceOnly': True})
                        log_message(f"💥 Killall: Closed {symbol}")
                        del ledger[side_key][coin]
                    except Exception as e: log_message(f"Killall error on {coin}: {e}")
            
            ctrl["killall"] = False
            ctrl["pause"] = True
            with open(BotConfig.CONTROL_FILE, 'w') as f: json.dump(ctrl, f)
            save_ledger(ledger)
            send_tg_msg("🚨 **KILLALL 執行完畢**\n所有倉位已市價清算，系統進入暫停保護模式。")
            return True
            
        if ctrl.get("pause", False):
            log_message("⏸️ 系統處於暫停狀態 (由外部控制檔觸發)。")
            return True
            
    except Exception as e: log_message(f"Control file error: {e}")
    return False

# ==========================================
# 4. 主迴圈 (Main Trading Engine)
# ==========================================
def run_trading():
    if not os.path.exists(BotConfig.REAL_LEDGER_FILE): return
    
    try:
        with open(BotConfig.REAL_LEDGER_FILE, "r") as f: ledger = json.load(f)
    except json.JSONDecodeError as e:
        msg = f"🚨 CRITICAL: Ledger JSON 損毀: {e}"
        log_message(msg); send_tg_msg(msg); return
    except Exception as e:
        log_message(f"🚨 CRITICAL: Ledger 讀取未知錯誤: {e}"); return
    
    for key in ["holdings", "shorts", "history", "daily_reports"]:
        if key not in ledger: ledger[key] = {} if key not in ["history", "daily_reports"] else []
    for key, def_val in [("consecutive_losses", 0), ("peak_equity", 0.0), ("daily_realized_pnl", 0.0), ("daily_kill_switch", False), ("daily_trades_count", 0), ("daily_start_equity", 1000.0)]:
        if key not in ledger: ledger[key] = def_val

    with open(BotConfig.CREDENTIALS_FILE, "r") as f: creds = json.load(f)

    ex = ccxt.binance({
        'apiKey': creds['api_key'], 
        'secret': creds['secret_key'], 
        'enableRateLimit': True, 
        'options': {'defaultType': 'future'}
    })

    adjusted_risk_pct = BotConfig.BASE_RISK_PER_TRADE_PCT 
    max_applied_risk_pct = None 
    btc_trend = "UNKNOWN"
    btc_adx_str = "N/A"
    regime_multiplier = 1.0
    avg_portfolio_corr = 0.0
    tw_now = datetime.now(timezone(timedelta(hours=8)))
    
    try:
        ex.load_markets() 
        log_message(f"--- Starting Scan v17.0.0 at {tw_now.strftime('%H:%M:%S')} ---")

        # 💡 V17.0: 外部中斷攔截
        if check_external_override(ex, ledger): return

        try:
            spot_ex = ccxt.binance({'apiKey': creds['api_key'], 'secret': creds['secret_key'], 'enableRateLimit': True})
            spot_bal = fetch_balance_safe(spot_ex)
            spot_total = spot_bal.get('total', {}).get('USDT', 0.0)
            
            non_usdt_assets = [asset for asset, amount in spot_bal.get('total', {}).items() if float(amount) > 0 and asset != 'USDT']
            if non_usdt_assets:
                spot_symbols = [f"{asset}/USDT" for asset in non_usdt_assets]
                try: spot_tickers = fetch_tickers_safe(spot_ex, spot_symbols)
                except: spot_tickers = fetch_tickers_safe(spot_ex)
                for asset in non_usdt_assets:
                    symbol = f"{asset}/USDT"
                    if symbol in spot_tickers: spot_total += float(spot_bal['total'][asset]) * spot_tickers[symbol]['last']
            
            fut_bal = fetch_balance_safe(ex)
            current_fut_free = fut_bal.get('USDT', {}).get('free', 0.0)
            fut_total = float(fut_bal.get('info', {}).get('totalMarginBalance', 0.0))
            
            total_equity = spot_total + fut_total
            if total_equity <= 0: return
            
            ledger["total_value_usdt"] = round(total_equity, 2)
            check_daily_reset(ledger, tw_now, total_equity)
            
            if ledger["daily_realized_pnl"] <= -ledger["daily_start_equity"] * BotConfig.MAX_DAILY_LOSS_PCT and not ledger["daily_kill_switch"]:
                ledger["daily_kill_switch"] = True
                save_ledger(ledger) 
                send_tg_msg(f"🚨 **DAILY KILL SWITCH 觸發** 🚨\n單日虧損達 3%，今日暫停新進場。")

            if total_equity > ledger["peak_equity"]: ledger["peak_equity"] = total_equity
                
            dd_pct = (ledger["peak_equity"] - total_equity) / ledger["peak_equity"] if ledger["peak_equity"] > 0 else 0
            drawdown_factor = max(0.5, 1.0 - (dd_pct - 0.15) * 2) if dd_pct > 0.15 else 1.0
            
        except Exception as e: 
            log_message(f"Balance Sync Error: {e}")
            return

        if ledger.get("pause_until"):
            pause_time = datetime.strptime(ledger["pause_until"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone(timedelta(hours=8)))
            if tw_now < pause_time: return
            else:
                del ledger["pause_until"]; ledger["consecutive_losses"] = 0
                save_ledger(ledger); send_tg_msg("🟢 冷靜期結束，恢復交易。")

        exits_executed, trades_executed = [], []

        market_cache = {}
        log_message("Prefetching market data...")
        for sym in SYMBOLS:
            market_cache[sym] = {
                '30m': get_indicators(ex, sym, '30m'),
                '4h': get_indicators(ex, sym, '4h', limit=300)
            }
            time.sleep(0.05) 
            
        btc_data = market_cache.get('BTC/USDT', {}).get('4h')
        btc_filter_msg = ""
        
        if isinstance(btc_data, tuple) and len(btc_data) == 4 and btc_data[1] is not None:
            _, btc_closed, _, btc_df = btc_data
            btc_trend = "LONG" if btc_closed['close'] > btc_closed['ema20'] > btc_closed['ema50'] else ("SHORT" if btc_closed['close'] < btc_closed['ema20'] < btc_closed['ema50'] else "NEUTRAL")
            btc_adx_str = f"{btc_closed['adx']:.2f}"
            btc_atr_sma20 = btc_df['atr'].rolling(20).mean().iloc[-2]
            
            if pd.notna(btc_atr_sma20) and btc_closed['atr'] > btc_atr_sma20 * 1.5:
                regime_multiplier = 0.5
                btc_filter_msg = f"🌪️ 市場波動劇烈，縮減 50% 風險。"
            elif btc_closed['adx'] < 18:
                btc_filter_msg = f"⚠️ BTC 盤整中 (ADX={btc_adx_str})，維持觀望。"
        else:
            log_message("BTC data invalid. Trend set to UNKNOWN.")
        
        adjusted_risk_pct = BotConfig.BASE_RISK_PER_TRADE_PCT * drawdown_factor * regime_multiplier
        
        tickers = fetch_tickers_safe(ex, SYMBOLS)
        try: funding_rates = fetch_funding_rates_safe(ex, SYMBOLS)
        except: funding_rates = {}

        # ==========================================
        # 5. 出場守衛 (Exit Guard)
        # ==========================================
        all_positions = fetch_positions_safe(ex)
        
        for side_key in ["holdings", "shorts"]:
            remaining = {}
            for coin, data in ledger.get(side_key, {}).items():
                try:
                    symbol = data["symbol"]
                    binance_pos = next((p for p in all_positions if p['info']['symbol'] == symbol.replace('/', '').replace(':USDT', '') and float(p['info']['positionAmt']) != 0), None)
                    if not binance_pos: continue
                    
                    data_30m = market_cache.get(symbol, {}).get('30m')
                    if not isinstance(data_30m, tuple) or len(data_30m) != 4 or data_30m[1] is None: 
                        remaining[coin] = data; continue
                    _, closed_k, prev_k, df = data_30m

                    curr_price = tickers[symbol]['last'] if symbol in tickers else closed_k['close']
                    side, entry_price, entry_atr = data['side'].lower(), float(data['avg_price']), float(data.get('entry_atr', 0))
                    partial_closed = data.get("partial_closed", False)
                    should_exit_full, should_exit_half, reason = False, False, ""
                    
                    if 'trailing_stop' not in data:
                        data['trailing_stop'] = entry_price - (2 * entry_atr) if side == 'long' else entry_price + (2 * entry_atr)
                    
                    if side == 'long':
                        new_ts = curr_price - (2 * closed_k['atr'])
                        if new_ts > data['trailing_stop']: data['trailing_stop'] = new_ts
                    else:
                        new_ts = curr_price + (2 * closed_k['atr'])
                        if new_ts < data['trailing_stop']: data['trailing_stop'] = new_ts

                    profit_side = (curr_price > entry_price) if side == 'long' else (curr_price < entry_price)
                    atr_distance = abs(curr_price - entry_price) / entry_atr if entry_atr > 0 else 0
                    
                    # 💡 V17.0: 單倉未實現虧損硬底線防禦
                    unrealized_pnl = (((curr_price - entry_price) / entry_price) if side == 'long' else ((entry_price - curr_price) / entry_price)) * (entry_price * abs(data['amount']))
                    if (unrealized_pnl / total_equity) <= -BotConfig.MAX_SINGLE_CUTOFF_PCT:
                        should_exit_full, reason = True, "🚨 絕對防爆線 (損失逾權益 1.5%)"

                    entry_time = datetime.strptime(data["time"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone(timedelta(hours=8)))
                    hold_hours = (tw_now - entry_time).total_seconds() / 3600
                    dynamic_hold_limit = BotConfig.MAX_HOLD_HOURS
                    # 💡 V17.0: 動態展期判斷修正為 closed_k['adx']
                    if profit_side and closed_k['adx'] > 25:
                        dynamic_hold_limit *= 1.5 

                    hard_stop_dist = 2 * entry_atr * BotConfig.SLIPPAGE_BUFFER
                    
                    if not should_exit_full and entry_atr > 0:
                        if side == 'long' and curr_price <= (entry_price - hard_stop_dist): should_exit_full, reason = True, "🚨 模型硬止損"
                        elif side == 'short' and curr_price >= (entry_price + hard_stop_dist): should_exit_full, reason = True, "🚨 模型硬止損"

                    if not should_exit_full and partial_closed:
                        if (side == 'long' and curr_price <= entry_price) or (side == 'short' and curr_price >= entry_price):
                            should_exit_full, reason = True, "🛡️ 保本防禦出場"

                    if not should_exit_full and hold_hours > dynamic_hold_limit:
                        should_exit_full, reason = True, f"⏳ 時間停損 (逾 {dynamic_hold_limit:.0f}h 未突破)"

                    if not should_exit_full and not should_exit_half and not partial_closed:
                        if profit_side and atr_distance >= 1.5 and entry_atr > 0:
                            should_exit_half, reason = True, "🎯 獲利 1.5x ATR 減倉"

                    if not should_exit_full and not should_exit_half and partial_closed:
                        if side == 'long' and curr_price <= data['trailing_stop']: should_exit_full, reason = True, "📉 ATR 移動停利"
                        elif side == 'short' and curr_price >= data['trailing_stop']: should_exit_full, reason = True, "📉 ATR 移動停利"

                    if not should_exit_full and not should_exit_half:
                        if (side == 'long' and closed_k['close'] < closed_k['ema50']) or (side == 'short' and closed_k['close'] > closed_k['ema50']):
                            should_exit_full, reason = True, "🛡️ 跌破 EMA50 絕對停損"

                    if should_exit_full:
                        try:
                            exit_qty = float(ex.amount_to_precision(symbol, abs(data['amount'])))
                            order = create_order_safe(ex, symbol, 'sell' if side == 'long' else 'buy', exit_qty, {'reduceOnly': True})
                            
                            try:
                                exact_realized_pnl, exact_fee, net_u_pnl = execute_and_reconcile_exit(ex, symbol, order['id'])
                            except Exception as rec_err:
                                log_message(f"Reconciliation Failed: {rec_err}")
                                actual_exit_price = order.get('average') or curr_price
                                gross_u_pnl = (((actual_exit_price - entry_price) / entry_price) if side == 'long' else ((entry_price - actual_exit_price) / entry_price)) * (entry_price * exit_qty)
                                default_prepaid = (entry_price * exit_qty) * BotConfig.TAKER_FEE_RATE
                                remaining_entry_fee = data.get('prepaid_entry_fee', default_prepaid) - data.get('used_entry_fee', 0.0)
                                exit_fee = (actual_exit_price * exit_qty) * BotConfig.TAKER_FEE_RATE
                                net_u_pnl = gross_u_pnl - remaining_entry_fee - exit_fee
                            
                            total_trade_pnl = data.get("realized_pnl", 0.0) + net_u_pnl
                            ledger["daily_realized_pnl"] += net_u_pnl
                            
                            if total_trade_pnl < 0: ledger["consecutive_losses"] += 1
                            else: ledger["consecutive_losses"] = 0
                            
                            if ledger["consecutive_losses"] >= BotConfig.MAX_CONSECUTIVE_LOSSES:
                                ledger["pause_until"] = (tw_now + timedelta(hours=BotConfig.PAUSE_HOURS_AFTER_DRAWDOWN)).strftime("%Y-%m-%d %H:%M:%S")
                                save_ledger(ledger) 
                            
                            ledger["history"].append({"action": "EXIT", "coin": coin, "side": side.upper(), "net_realized_usdt": net_u_pnl, "total_trade_pnl": total_trade_pnl, "reason": reason, "time": tw_now.strftime("%Y-%m-%d %H:%M:%S")})
                            exits_executed.append(f"🔴 [清倉] {coin} ({side.upper()})\n   - 尾倉淨損益：{net_u_pnl:.2f} U\n   - 該筆總結：{total_trade_pnl:.2f} U")
                        except Exception as e:
                            log_message(f"Exit Failed {coin}: {e}"); remaining[coin] = data
                            
                    elif should_exit_half:
                        net_u_pnl_h = 0.0
                        allocated_entry_fee = 0.0
                        try:
                            half_qty = float(ex.amount_to_precision(symbol, abs(data['amount']) / 2))
                            order = create_order_safe(ex, symbol, 'sell' if side == 'long' else 'buy', half_qty, {'reduceOnly': True})
                            
                            try:
                                exact_realized_pnl, exact_fee, net_u_pnl_h = execute_and_reconcile_exit(ex, symbol, order['id'])
                                default_prepaid = (entry_price * float(data['amount'])) * BotConfig.TAKER_FEE_RATE
                                prepaid_fee = data.get('prepaid_entry_fee', default_prepaid)
                                allocated_entry_fee = (prepaid_fee - data.get('used_entry_fee', 0.0)) * (half_qty / float(abs(data['amount'])))
                                # 💡 V17.0: 記錄精確的手續費對帳
                                data['accumulated_reconciled_fee'] = data.get('accumulated_reconciled_fee', 0.0) + exact_fee
                            except Exception as rec_err:
                                log_message(f"Half Exit Recon Failed: {rec_err}")
                                actual_exit_price = order.get('average') or curr_price
                                gross_u_pnl_h = (((actual_exit_price - entry_price) / entry_price) if side == 'long' else ((entry_price - actual_exit_price) / entry_price)) * (entry_price * half_qty)
                                default_prepaid = (entry_price * float(data['amount'])) * BotConfig.TAKER_FEE_RATE
                                prepaid_fee = data.get('prepaid_entry_fee', default_prepaid)
                                allocated_entry_fee = (prepaid_fee - data.get('used_entry_fee', 0.0)) * (half_qty / float(abs(data['amount'])))
                                exit_fee_h = (actual_exit_price * half_qty) * BotConfig.TAKER_FEE_RATE
                                net_u_pnl_h = gross_u_pnl_h - allocated_entry_fee - exit_fee_h
                                
                            data['amount'] = abs(data['amount']) - half_qty 
                            data['partial_closed'] = True
                            data['used_entry_fee'] = data.get('used_entry_fee', 0.0) + allocated_entry_fee
                            data['realized_pnl'] = data.get('realized_pnl', 0.0) + net_u_pnl_h
                            ledger["daily_realized_pnl"] += net_u_pnl_h
                            
                            remaining[coin] = data
                            exits_executed.append(f"🟠 [減倉] {coin} ({side.upper()})\n   - 淨落袋：{net_u_pnl_h:.2f} USDT")
                        except Exception as e:
                            log_message(f"Half Exit Failed {coin}: {e}"); remaining[coin] = data
                    else: remaining[coin] = data
                except Exception as e: log_message(f"Guard Error ({coin}): {e}"); remaining[coin] = data
            ledger[side_key] = remaining

        # ==========================================
        # 6. 進場掃描 (Entry Scan)
        # ==========================================
        returns_cache = {} 
        current_portfolio_risk, avg_portfolio_corr = calculate_covariance_portfolio_risk(ledger, ex, returns_cache)
        
        if avg_portfolio_corr > BotConfig.HIGH_CORR_THRESHOLD:
            adjusted_risk_pct *= BotConfig.HIGH_CORR_PENALTY
            log_message(f"Portfolio Correlation high ({avg_portfolio_corr:.2f}). Applied penalty.")

        sector_counts = {sec: 0 for sec in SECTORS.keys()}
        current_exposure = 0.0
        for side in ["holdings", "shorts"]:
            for data in ledger.get(side, {}).values():
                sec = get_sector(data["symbol"])
                if sec in sector_counts: sector_counts[sec] += 1
                current_exposure += float(abs(data['amount'])) * data['avg_price']
        
        if ledger.get("daily_kill_switch", False): log_message("Daily Kill Switch active. Skipping entries.")
        elif btc_trend == "UNKNOWN": log_message("BTC data UNKNOWN. Skipping entries.")
        elif ledger.get("daily_trades_count", 0) >= BotConfig.MAX_DAILY_TRADES: log_message("Max daily trades reached. Skipping entries.")
        else:
            for symbol in SYMBOLS:
                try:
                    coin = symbol.split('/')[0]
                    target_sector = get_sector(symbol)
                    
                    if len(ledger.get("holdings", {})) + len(ledger.get("shorts", {})) >= BotConfig.MAX_CONCURRENT_TRADES: break
                    if target_sector != 'UNKNOWN' and sector_counts[target_sector] >= BotConfig.MAX_TRADES_PER_SECTOR: continue
                    if current_fut_free < BotConfig.MIN_USDT_RESERVE: break
                    if coin in ledger["holdings"] or coin in ledger["shorts"] or check_cooldown(coin, ledger, tw_now): continue
                    
                    fr_data = funding_rates.get(symbol, {}) if isinstance(funding_rates, dict) else {}
                    funding_rate = float(fr_data.get('fundingRate') or fr_data.get('info', {}).get('lastFundingRate') or 0.0)
                    
                    data_4h = market_cache.get(symbol, {}).get('4h')
                    if not isinstance(data_4h, tuple) or len(data_4h) != 4 or data_4h[1] is None: continue
                    _, closed_4h, _, df_4h = data_4h
                    
                    trend_4h = "LONG" if closed_4h['close'] > closed_4h['ema20'] > closed_4h['ema50'] and closed_4h['adx'] > 20 else ("SHORT" if closed_4h['close'] < closed_4h['ema20'] < closed_4h['ema50'] and closed_4h['adx'] > 20 else "NEUTRAL")
                    
                    if trend_4h == "LONG" and btc_trend == "SHORT": continue
                    if trend_4h == "SHORT" and btc_trend == "LONG": continue
                    if trend_4h == "NEUTRAL": continue

                    data_30m = market_cache.get(symbol, {}).get('30m')
                    if not isinstance(data_30m, tuple) or len(data_30m) != 4 or data_30m[1] is None: continue
                    _, closed_k, prev_k, _ = data_30m
                    
                    realtime_price = tickers[symbol]['last'] if symbol in tickers else closed_k['close']
                    
                    score, side, reasons = 0, None, []
                    is_long_30m = closed_k['close'] > closed_k['ema20'] and closed_k['ema20'] > closed_k['ema50']
                    is_short_30m = closed_k['close'] < closed_k['ema20'] and closed_k['ema20'] < closed_k['ema50']
                    vol_multiplier = closed_k['volume'] / closed_k['vol_sma20'] if closed_k['vol_sma20'] > 0 else 1
                    
                    rsi_long_ok = (40 <= closed_k['rsi'] <= 70) or (closed_k['rsi'] > 70 and vol_multiplier > 2.5)
                    rsi_short_ok = (30 <= closed_k['rsi'] <= 60) or (closed_k['rsi'] < 30 and vol_multiplier > 2.5)

                    if is_long_30m and trend_4h == "LONG" and rsi_long_ok:
                        if funding_rate > BotConfig.MAX_FUNDING_RATE: continue
                        side = "LONG"; reasons.append("✨ 共振做多")
                        if closed_k['rsi'] > prev_k['rsi']: score += 35; reasons.append("📈 RSI強")
                        if closed_4h['adx'] > 30: score += 10; reasons.append("🔥 趨勢強")
                        if closed_k['macd_hist'] > prev_k['macd_hist']: score += 30; reasons.append("🚀 MACD確認")
                        if vol_multiplier > 2.5: score += 45; reasons.append(f"🌋 巨量")
                        elif vol_multiplier > 1.5: score += 30; reasons.append("📊 增量")
                            
                    elif is_short_30m and trend_4h == "SHORT" and rsi_short_ok:
                        if funding_rate < -BotConfig.MAX_FUNDING_RATE: continue
                        side = "SHORT"; reasons.append("✨ 共振做空")
                        if closed_k['rsi'] < prev_k['rsi']: score += 35; reasons.append("📉 RSI弱")
                        if closed_4h['adx'] > 30: score += 10; reasons.append("🔥 趨勢強")
                        if closed_k['macd_hist'] < prev_k['macd_hist']: score += 30; reasons.append("🚀 MACD確認")
                        if vol_multiplier > 2.5: score += 45; reasons.append(f"🌋 巨量")
                        elif vol_multiplier > 1.5: score += 30; reasons.append("📊 增量")

                    if score >= 70:
                        lev = 4 if score >= 100 else (3 if score >= 85 else 2)
                        ex.set_leverage(lev, symbol)
                        
                        market_info = ex.market(symbol)
                        min_notional = market_info.get('limits', {}).get('cost', {}).get('min', 5.0)
                        hybrid_atr = max(closed_k['atr'], closed_4h['atr'] * 0.5)
                        if hybrid_atr <= 0: continue
                        
                        realized_vol = df_4h['realized_vol'].iloc[-1] if 'realized_vol' in df_4h.columns and not pd.isna(df_4h['realized_vol'].iloc[-1]) else 1.0
                        raw_vol_scalar = BotConfig.TARGET_ANNUAL_VOL / max(realized_vol, 0.1)
                        vol_scalar = np.clip(raw_vol_scalar, 0.5, 1.5) 
                        
                        final_risk_pct = min(adjusted_risk_pct * vol_scalar, BotConfig.MAX_SINGLE_RISK_PCT)
                        max_applied_risk_pct = max(max_applied_risk_pct, final_risk_pct) if max_applied_risk_pct is not None else final_risk_pct
                        
                        risk_usdt = total_equity * final_risk_pct
                        stop_distance = 2 * hybrid_atr * BotConfig.SLIPPAGE_BUFFER
                        
                        raw_qty = risk_usdt / stop_distance
                        notional_value = raw_qty * realtime_price
                        required_margin = notional_value / lev
                        max_margin = total_equity * BotConfig.MAX_MARGIN_PER_TRADE_PCT
                        
                        if required_margin > max_margin:
                            required_margin = max_margin
                            notional_value = required_margin * lev
                            raw_qty = notional_value / realtime_price
                        
                        qty = float(ex.amount_to_precision(symbol, raw_qty))
                        actual_notional = qty * realtime_price
                        
                        simulated_port_risk, _ = calculate_covariance_portfolio_risk(ledger, ex, returns_cache, symbol, side, actual_notional)
                        
                        if actual_notional < min_notional: continue
                        if (current_exposure + actual_notional) / total_equity > BotConfig.MAX_EXPOSURE_RATIO: continue
                        if (simulated_port_risk / total_equity) > BotConfig.MAX_PORTFOLIO_RISK_PCT: 
                            log_message(f"MPT Limit: Adding {symbol} exceeds Covariance Risk. Skipping.")
                            continue 
                        if required_margin > current_fut_free: continue
                        
                        try:
                            order = create_order_safe(ex, symbol, 'buy' if side == "LONG" else 'sell', qty, {'reduceOnly': False})
                            time.sleep(1.0) 
                            fetched_order = fetch_order_safe(ex, order['id'], symbol)
                            
                            if fetched_order.get('status') == 'closed' and float(fetched_order.get('filled', 0)) > 0:
                                actual_entry_price = fetched_order.get('average') or realtime_price
                                hard_stop_price = actual_entry_price - stop_distance if side == 'LONG' else actual_entry_price + stop_distance
                                
                                active_pos = next((p for p in fetch_positions_safe(ex, [symbol]) if p['symbol'] == symbol), None)
                                liq_price = float(active_pos['liquidationPrice']) if active_pos and 'liquidationPrice' in active_pos else None
                                
                                if liq_price and liq_price > 0:
                                    if (side == 'LONG' and hard_stop_price <= liq_price * 1.015) or (side == 'SHORT' and hard_stop_price >= liq_price * 0.985):
                                        log_message(f"🚨 EJECT: Hard Stop breached Safety Margin of Liq Price for {symbol}. Closing.")
                                        create_order_safe(ex, symbol, 'sell' if side == 'LONG' else 'buy', qty, {'reduceOnly': True})
                                        continue 

                                entry_fee_total = actual_entry_price * qty * BotConfig.TAKER_FEE_RATE
                                entry_data = {"symbol": symbol, "amount": qty, "avg_price": actual_entry_price, "leverage": lev, "side": side, "score": score, "time": tw_now.strftime("%Y-%m-%d %H:%M:%S"), "partial_closed": False, "entry_atr": hybrid_atr, "current_atr": hybrid_atr, "realized_pnl": 0.0, "prepaid_entry_fee": entry_fee_total, "used_entry_fee": 0.0, "trailing_stop": hard_stop_price}
                                
                                ledger["holdings" if side == "LONG" else "shorts"][coin] = entry_data
                                ledger["daily_trades_count"] = ledger.get("daily_trades_count", 0) + 1
                                
                                trades_executed.append(f"💰 [建倉] {coin} ({side})\n   - 均價：{actual_entry_price:.4f}\n   - 標的波調：{vol_scalar:.2f}x\n   - 真實強平：{liq_price if liq_price else 'N/A'}\n   - 理由：{', '.join(reasons)}")
                                
                                current_portfolio_risk = simulated_port_risk
                                current_exposure += actual_notional
                                current_fut_free -= required_margin
                                sector_counts[target_sector] += 1
                            else:
                                raise Exception(f"Order not fully filled. Status: {fetched_order.get('status')}")
                        except Exception as e:
                            log_message(f"Entry Failed for {symbol}: {e}")
                except Exception as e: log_message(f"Scan error ({symbol}): {e}")

        if len(ledger["history"]) > 500: ledger["history"] = ledger["history"][-500:]
        save_ledger(ledger)
        
        applied_risk_str = f"{max_applied_risk_pct*100:.2f}%" if max_applied_risk_pct is not None else "未觸發"
        
        report = f"🚀 【Lesley 引擎 v17.0.0 - 封頂實盤版】\n\n"
        report += f"📈 **BTC 狀態**：ADX = **{btc_adx_str}** ({btc_trend})\n"
        report += f"🛡️ **動態風險率**：{adjusted_risk_pct*100:.2f}% / {applied_risk_str}\n"
        report += f"⚠️ **組合共變風險**：{(current_portfolio_risk / total_equity)*100:.2f}% (極限 {BotConfig.MAX_PORTFOLIO_RISK_PCT*100}%)\n"
        report += f"📉 **組合相關性**：{avg_portfolio_corr:.2f} {'(⚠️ 降速開啟)' if avg_portfolio_corr > BotConfig.HIGH_CORR_THRESHOLD else ''}\n"
        report += f"🛑 **今日淨損益**：{ledger.get('daily_realized_pnl', 0.0):.2f} U {'(💀 KILL SWITCH)' if ledger.get('daily_kill_switch') else ''}\n\n"
        
        if btc_filter_msg: report += btc_filter_msg + "\n\n"
        if exits_executed: report += "🛡️ **平倉淨結算**：\n" + "\n".join(exits_executed) + "\n\n"
        if trades_executed: report += "💰 **建倉通知**：\n" + "\n".join(trades_executed) + "\n\n"
        if not exits_executed and not trades_executed: report += "😴 **矩陣監控中**：企業級模型平穩運行。❤️\n\n"
            
        report += f"📊 **即時總權益**：{ledger.get('total_value_usdt', 0.0):.2f} USDT"
        send_tg_msg(report)
        
    except Exception as e: 
        log_message(f"Global Error: {e}")
        send_tg_msg(f"🚨 系統發生致命錯誤，掃描中斷：\n{e}")

if __name__ == "__main__":
    run_trading()
