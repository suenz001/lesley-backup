import ccxt
import pandas as pd
import pandas_ta as ta
import numpy as np
import json
import os
import time
import requests
from datetime import datetime, timedelta, timezone
import subprocess
import math
import logging
from logging.handlers import RotatingFileHandler
from functools import wraps
import fcntl

# Lesley Real Trading Script - Version 32.4.0-Pro (完整宗師版)
# Upgraded: Complete Telemetry for Smart Market Orders, Perfected Data Loop

# ==========================================
# 1. 全局配置 (Bot Configuration)
# ==========================================
class BotConfig:
    VERSION = "32.4.0-Pro (完整宗師版)"

    WORKSPACE_DIR = os.getenv("LESLEY_WORKSPACE", "/home/ubuntu/.openclaw/workspace")
    CREDENTIALS_FILE = os.path.join(WORKSPACE_DIR, "credentials/binance_api.json")
    REAL_LEDGER_FILE = os.path.join(WORKSPACE_DIR, "memory/real_trading_v1.json")
    REAL_LOG_FILE = os.path.join(WORKSPACE_DIR, "memory/real_trading.log")
    CONTROL_FILE = os.path.join(WORKSPACE_DIR, "memory/control.json")
    DASHBOARD_FILE = os.path.join(WORKSPACE_DIR, "memory/dashboard.html")

    TARGET_USER_TG = "1136542004"

    BASE_RISK_PER_TRADE_PCT = 0.015
    MAX_SINGLE_RISK_PCT = 0.035
    MAX_SINGLE_CUTOFF_PCT = 0.025
    TARGET_ANNUAL_VOL = 0.35

    MAX_PORTFOLIO_RISK_PCT = 0.20
    LIQUIDITY_MULTIPLIER = 1.1
    MAX_MARGIN_PER_TRADE_PCT = 0.08
    SLIPPAGE_BUFFER = 1.2
    MAX_EXPOSURE_RATIO = 1.25
    MAX_DAILY_LOSS_PCT = 0.05
    MAX_FUNDING_RATE = 0.0005
    
    MAKER_FEE_RATE = 0.0002  
    TAKER_FEE_RATE = 0.0005  
    EST_FUNDING_FEE_PER_8H = 0.0005 

    ENTRY_TIMEOUT = 45 
    MAX_MARKET_SLIPPAGE_PCT = 0.005 

    LOOKBACK_STRUCTURE = 48
    BB_STD = 2.0
    STRUCTURE_BOUNCE_HOURS_HALF = 4
    STRUCTURE_BOUNCE_HOURS_FULL = 8

    HIGH_CORR_THRESHOLD = 0.80
    HIGH_CORR_PENALTY = 0.85

    MIN_USDT_RESERVE = 50.0
    MAX_CONCURRENT_TRADES = 8
    MAX_TRADES_PER_SECTOR = 4
    MAX_DAILY_TRADES = 30

    DIR_CONSECUTIVE_LOSSES = 4
    DIR_PAUSE_HOURS = 6

    MAX_CONSECUTIVE_LOSSES = 8
    PAUSE_HOURS_AFTER_DRAWDOWN = 6

    COOLDOWN_HOURS = 4
    MAX_HOLD_HOURS = 96
    MAX_REPORT_DAYS = 90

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
                    log_message(f"⚠️ API Exception ({retry_count}/{max_retries}): {e}. Retrying...")
                    time.sleep(sleep_time)
            log_message(f"🚨 API FATAL.")
            raise Exception("Max retries exceeded.")
        return wrapper
    return decorator

class SystemLock:
    def __init__(self, lock_file_path):
        self.lock_file_path = lock_file_path
        self.lock_file = None

    def __enter__(self):
        self.lock_file = open(self.lock_file_path, "w")
        try:
            fcntl.flock(self.lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.lock_file.close()
            raise
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.lock_file:
            try:
                fcntl.flock(self.lock_file, fcntl.LOCK_UN)
                self.lock_file.close()
            except:
                pass

@retry_api()
def fetch_ohlcv_safe(ex, symbol, timeframe, limit): return ex.fetch_ohlcv(symbol, timeframe, limit=limit)
@retry_api()
def fetch_balance_safe(ex): return ex.fetch_balance()
@retry_api()
def fetch_tickers_safe(ex, symbols=None): return ex.fetch_tickers(symbols) if symbols else ex.fetch_tickers()
@retry_api()
def fetch_positions_safe(ex, symbols=None): return ex.fetch_positions(symbols) if symbols else ex.fetch_positions()
@retry_api()
def create_order_safe(ex, symbol, order_type, side, amount, price=None, params={}): 
    return ex.create_order(symbol, order_type, side, amount, price, params)
@retry_api()
def fetch_order_safe(ex, order_id, symbol): return ex.fetch_order(order_id, symbol)
@retry_api()
def fetch_funding_rates_safe(ex, symbols): return ex.fetch_funding_rates(symbols)

def get_sector(symbol):
    for sector_name, coins in SECTORS.items():
        if symbol in coins: return sector_name
    return 'UNKNOWN'

# ==========================================
# 3. 核心運算與數學模型
# ==========================================

def detect_divergence(df, lookback=15):
    valid_df = df[['low', 'high', 'rsi']].dropna()
    if len(valid_df) < lookback + 5: return False, False
    
    recent_price_min = valid_df['low'].iloc[-5:].min()
    past_price_min = valid_df['low'].iloc[-lookback:-8].min() 
    recent_rsi_min = valid_df['rsi'].iloc[-5:].min()
    past_rsi_min = valid_df['rsi'].iloc[-lookback:-8].min()
    
    bullish_div = (recent_price_min < past_price_min) and (recent_rsi_min > past_rsi_min) and (recent_rsi_min < 45)

    recent_price_max = valid_df['high'].iloc[-5:].max()
    past_price_max = valid_df['high'].iloc[-lookback:-8].max()
    recent_rsi_max = valid_df['rsi'].iloc[-5:].max()
    past_rsi_max = valid_df['rsi'].iloc[-lookback:-8].max()
    
    bearish_div = (recent_price_max > past_price_max) and (recent_rsi_max < past_rsi_max) and (recent_rsi_max > 55)

    return bullish_div, bearish_div

def check_historical_resonance(df_30m, side, lookback=6):
    bonus = 0
    reason = ""
    if len(df_30m) < lookback + 2: return 0, ""
    
    if side == "LONG":
        if df_30m['pinbar_bull'].iloc[-lookback:-1].any():
            bonus += 8; reason += " 📜近期底部針型"
        if df_30m['obv_price_div_bull'].iloc[-lookback:-1].any():
            bonus += 8; reason += " 📦OBV吃貨殘留"
        recent_rsi = df_30m['rsi'].iloc[-5:-1]
        rsi_net_rising = (recent_rsi.iloc[-1] - recent_rsi.iloc[0]) > 3.0
        rsi_above_min = recent_rsi.min() < 46
        if len(recent_rsi) >= 4 and rsi_net_rising and rsi_above_min:
            bonus += 8; reason += " 📈RSI淨向回升"
            
    elif side == "SHORT":
        if df_30m['pinbar_bear'].iloc[-lookback:-1].any():
            bonus += 8; reason += " 📜近期頂部針型"
        if df_30m['obv_price_div_bear'].iloc[-lookback:-1].any():
            bonus += 8; reason += " 📦OBV出貨殘留"
        recent_rsi = df_30m['rsi'].iloc[-5:-1]
        rsi_net_falling = (recent_rsi.iloc[0] - recent_rsi.iloc[-1]) > 3.0
        rsi_below_max = recent_rsi.max() > 54
        if len(recent_rsi) >= 4 and rsi_net_falling and rsi_below_max:
            bonus += 8; reason += " 📉RSI淨向震落"
            
    return min(bonus, 20), reason.strip()

def get_indicators(exchange, symbol, timeframe='30m', limit=300):
    try:
        bars = fetch_ohlcv_safe(exchange, symbol, timeframe, limit)
        df = pd.DataFrame(bars, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        df.index = pd.to_datetime(df['timestamp'], unit='ms')
        
        if len(df) < 5:
            return None, None, None, None

        df['ema20'] = ta.ema(df['close'], length=20)
        df['ema50'] = ta.ema(df['close'], length=50)
        df['atr'] = ta.atr(df['high'], df['low'], df['close'], length=14)
        df['rsi'] = ta.rsi(df['close'], length=14)

        bb = ta.bbands(df['close'], length=20, std=BotConfig.BB_STD)
        if bb is not None:
            bbl_col = [c for c in bb.columns if 'BBL' in c][0]
            bbu_col = [c for c in bb.columns if 'BBU' in c][0]
            df['bb_lower'] = bb[bbl_col]
            df['bb_upper'] = bb[bbu_col]
        else:
            df['bb_lower'] = np.nan; df['bb_upper'] = np.nan

        df['support_zone'] = df['low'].rolling(window=BotConfig.LOOKBACK_STRUCTURE).min()
        df['resistance_zone'] = df['high'].rolling(window=BotConfig.LOOKBACK_STRUCTURE).max()
        df['support_touches'] = (df['low'] <= df['support_zone'] * 1.005).rolling(window=BotConfig.LOOKBACK_STRUCTURE).sum()
        df['resistance_touches'] = (df['high'] >= df['resistance_zone'] * 0.995).rolling(window=BotConfig.LOOKBACK_STRUCTURE).sum()

        adx_df = ta.adx(df['high'], df['low'], df['close'], length=14)
        if adx_df is not None:
            adx_cols = [c for c in adx_df.columns if c.startswith('ADX')]
            df['adx'] = adx_df[adx_cols[0]] if adx_cols else 0.0
        else: df['adx'] = 0.0

        if timeframe == '30m' or (symbol == 'BTC/USDT' and timeframe == '4h'):
            macd = ta.macd(df['close'], fast=12, slow=26, signal=9)
            df = pd.concat([df, macd], axis=1)
            df.rename(columns={'MACD_12_26_9': 'macd', 'MACDh_12_26_9': 'macd_hist', 'MACDs_12_26_9': 'macd_signal'}, inplace=True)
            df['vol_sma20'] = ta.sma(df['volume'], length=20)

            if timeframe == '30m':
                df['typical_price'] = (df['high'] + df['low'] + df['close']) / 3
                df['pv'] = df['typical_price'] * df['volume']
                df['vwap'] = df['pv'].rolling(window=48).sum() / df['volume'].rolling(window=48).sum()
                
                vwap_slope_raw = df['vwap'].diff(3) / df['vwap'].shift(3)
                df['vwap_slope'] = vwap_slope_raw.replace([np.inf, -np.inf], np.nan)
                
                df['obv'] = ta.obv(df['close'], df['volume'])
                df['obv_price_div_bull'] = (df['close'] < df['close'].shift(5)) & (df['obv'] > df['obv'].shift(5))
                df['obv_price_div_bear'] = (df['close'] > df['close'].shift(5)) & (df['obv'] < df['obv'].shift(5))

                body = abs(df['close'] - df['open'])
                wick_up = df['high'] - df[['open', 'close']].max(axis=1)
                wick_down = df[['open', 'close']].min(axis=1) - df['low']
                total_range = df['high'] - df['low'] + 1e-9

                df['engulfing_bull'] = (df['close'] > df['open']) & (df['open'] <= df['close'].shift(1)) & (df['close'] > df['open'].shift(1))
                df['engulfing_bear'] = (df['close'] < df['open']) & (df['open'] >= df['close'].shift(1)) & (df['close'] < df['open'].shift(1))

                df['pinbar_bull'] = (wick_down > body * 2.0) & (wick_up < body) & (wick_down / total_range > 0.5)
                df['pinbar_bear'] = (wick_up > body * 2.0) & (wick_down < body) & (wick_up / total_range > 0.5)

        if timeframe == '4h':
            returns = df['close'].pct_change().dropna()
            df['realized_vol'] = returns.ewm(span=60).std() * math.sqrt(2190)

        df = df.ffill()
        return df.iloc[-1], df.iloc[-2], df.iloc[-3], df
    except Exception as e:
        log_message(f"Indicator Error ({symbol}): {e}"); return None, None, None, None

def check_cooldown(coin, candidate_side, ledger, tw_now, hours=BotConfig.COOLDOWN_HOURS):
    for h in reversed(ledger.get("history", [])):
        if h.get("coin") != coin: continue
        if h.get("side", "").upper() != candidate_side.upper(): continue
        
        if h.get("net_realized_usdt", 0) < 0:
            try:
                last_sl_time = datetime.strptime(h["time"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone(timedelta(hours=8)))
                if (tw_now - last_sl_time).total_seconds() < hours * 3600: 
                    return True
            except: pass
        return False
    return False

def calculate_covariance_portfolio_risk(ledger, exchange, returns_cache, total_equity, market_cache, candidate_symbol=None, candidate_side=None, candidate_notional=0.0):
    if total_equity <= 0: return 0.0, 0.0, 1.0
    active_symbols = []
    notional_weights = []

    for side in ["holdings", "shorts"]:
        for data in ledger.get(side, {}).values():
            active_symbols.append(data["symbol"])
            direction = 1 if data['side'].upper() == 'LONG' else -1
            notional_weights.append(float(data['amount']) * float(data['avg_price']) * direction)

    if candidate_symbol:
        if candidate_symbol not in active_symbols:
            active_symbols.append(candidate_symbol)
            notional_weights.append(candidate_notional * (1 if candidate_side == 'LONG' else -1))

    if not active_symbols: return 0.0, 0.0, 1.0

    w_raw = np.array(notional_weights)
    w_pct = w_raw / total_equity

    if len(active_symbols) == 1:
        sym = active_symbols[0]
        if sym in returns_cache and returns_cache[sym] is not None and len(returns_cache[sym]) > 1:
            vol = pd.Series(returns_cache[sym]).ewm(span=60).std().iloc[-1] * math.sqrt(2190)
        else: vol = 0.5
        scalar = np.clip(BotConfig.TARGET_ANNUAL_VOL / max(vol, 0.05), 0.5, 1.0)
        return abs(w_pct[0]) * 0.10 * total_equity * BotConfig.LIQUIDITY_MULTIPLIER, 0.0, scalar

    try:
        for sym in active_symbols:
            if sym not in returns_cache:
                if market_cache and sym in market_cache and market_cache[sym].get('4h'):
                    _, _, _, df_4h = market_cache[sym]['4h']
                    returns_cache[sym] = df_4h['close'].pct_change().dropna().values
                else:
                    bars = fetch_ohlcv_safe(exchange, sym, '4h', limit=240)
                    df = pd.DataFrame(bars, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
                    returns_cache[sym] = df['close'].pct_change().dropna().values

        valid_symbols = [s for s in active_symbols if s in returns_cache and returns_cache[s] is not None]
        if len(valid_symbols) < 2: return sum([abs(w) * 0.10 for w in w_raw]), 0.0, 1.0

        min_len = min([len(returns_cache[s]) for s in valid_symbols])
        df_returns = pd.DataFrame({s: returns_cache[s][-min_len:] for s in valid_symbols})
        w_pct = np.array([w_pct[active_symbols.index(s)] for s in valid_symbols])
        
        raw_cov_matrix = df_returns.cov().values
        corr_matrix = df_returns.corr().values
        
        lambda_shrink = 0.20
        var_diag = np.diag(np.diag(raw_cov_matrix))
        shrink_cov_matrix = (1 - lambda_shrink) * raw_cov_matrix + lambda_shrink * var_diag

        simulated_port_returns_pct = np.dot(df_returns.values, w_pct)
        var_95_pct = np.percentile(simulated_port_returns_pct, 5)
        tail_losses_pct = simulated_port_returns_pct[simulated_port_returns_pct <= var_95_pct]
        cvar_95_pct = abs(tail_losses_pct.mean()) if len(tail_losses_pct) > 0 else abs(var_95_pct)

        net_exposure_pct = abs(sum(w_pct))
        gross_exposure_pct = sum(np.abs(w_pct))
        shock_loss_pct = (net_exposure_pct * 0.15) + (gross_exposure_pct * 0.05)

        final_tail_risk_pct = max(cvar_95_pct, shock_loss_pct)
        port_stress_risk = final_tail_risk_pct * total_equity * BotConfig.LIQUIDITY_MULTIPLIER

        port_variance_pct = np.dot(w_pct.T, np.dot(shrink_cov_matrix, w_pct))
        port_annual_vol = math.sqrt(max(0.0, port_variance_pct)) * math.sqrt(2190)
        port_vol_scalar = np.clip(BotConfig.TARGET_ANNUAL_VOL / max(port_annual_vol, 0.05), 0.5, 1.0)

        N = len(corr_matrix)
        avg_corr = (np.sum(corr_matrix) - N) / (N * (N - 1)) if N > 1 else 0.0

        return port_stress_risk, avg_corr, port_vol_scalar
    except Exception as e:
        log_message(f"Quant Math Error: {e}")
        return sum([abs(w) * 0.10 for w in w_raw]), 0.0, 1.0

# ==========================================
# V28 Dashboard & Reporting Utils
# ==========================================
def generate_html_dashboard(ledger):
    reports = ledger.get("daily_reports", [])
    if not reports: return
    rows = ""
    stats = ledger.get("monthly_stats", {})
    monthly_pnl = stats.get("pnl", 0.0)
    max_dd = stats.get("max_dd", 0.0)

    for r in reversed(reports[-30:]):
        pnl_color = "green" if r.get('net_pnl', 0) > 0 else "red"
        rows += f"<tr><td>{r['date']}</td><td style='color:{pnl_color}'><b>{r['net_pnl']:.2f}</b></td><td>{r['win_rate']:.1f}%</td><td>{r['total_trades']}</td><td>{r['end_equity']:.2f}</td></tr>"

    html = f"""
    <html><head><title>Lesley Quant Dashboard</title>
    <style>body{{font-family: Arial; padding: 20px; background-color: #121212; color: #e0e0e0;}}
    table{{width: 100%; border-collapse: collapse; margin-top: 20px;}} th, td{{padding: 10px; border-bottom: 1px solid #333; text-align: center;}}
    th{{background-color: #1f1f1f;}} h1, h3{{color: #bb86fc;}}</style></head>
    <body><h1>Lesley V{BotConfig.VERSION} Dashboard</h1>
    <h3>當月累計 PnL: {monthly_pnl:.2f} USDT | 歷史最大回撤: {max_dd:.2f} USDT</h3>
    <table><tr><th>Date</th><th>Net PnL (USDT)</th><th>Win Rate</th><th>Trades</th><th>End Equity</th></tr>{rows}</table></body></html>
    """
    try:
        with open(BotConfig.DASHBOARD_FILE, "w") as f: f.write(html)
    except: pass

def update_monthly_stats(ledger, daily_net_pnl):
    tw_now = datetime.now(timezone(timedelta(hours=8)))
    current_month = tw_now.strftime("%Y-%m")
    stats = ledger.setdefault("monthly_stats", {"month": current_month, "pnl": 0.0, "max_dd": 0.0, "peak_pnl": 0.0, "running_pnl": 0.0})

    if stats.get("month") != current_month:
        stats["month"] = current_month
        stats["pnl"] = 0.0

    stats["pnl"] += daily_net_pnl
    stats["running_pnl"] += daily_net_pnl

    if stats["running_pnl"] > stats["peak_pnl"]:
        stats["peak_pnl"] = stats["running_pnl"]

    drawdown = stats["peak_pnl"] - stats["running_pnl"]
    if drawdown > stats["max_dd"]:
        stats["max_dd"] = drawdown

def send_daily_summary_report(ledger, old_date, start_equity, end_equity):
    daily_history = [h for h in ledger.get("history", []) if h.get("time", "").startswith(old_date)]
    total_trades = len(daily_history)
    wins = [h for h in daily_history if h.get("net_realized_usdt", 0) > 0]
    losses = [h for h in daily_history if h.get("net_realized_usdt", 0) <= 0]

    win_rate = (len(wins) / total_trades * 100) if total_trades > 0 else 0.0
    gross_profit = sum(h.get("net_realized_usdt", 0) for h in wins)
    gross_loss = sum(h.get("net_realized_usdt", 0) for h in losses)
    net_pnl = gross_profit + gross_loss

    update_monthly_stats(ledger, net_pnl)
    total_reconciled_fee = sum([data.get('accumulated_reconciled_fee', 0.0) for side in ["holdings", "shorts"] for data in ledger.get(side, {}).values()])

    sector_exposure = {sec: {'LONG': 0.0, 'SHORT': 0.0} for sec in SECTORS.keys()}
    for side_name in ["holdings", "shorts"]:
        for data in ledger.get(side_name, {}).values():
            sec = get_sector(data["symbol"])
            if sec in sector_exposure:
                dir_key = 'LONG' if side_name == 'holdings' else 'SHORT'
                sector_exposure[sec][dir_key] += float(data['amount']) * float(data['avg_price'])

    heatmap_str = ""
    total_exp = sum([exposure['LONG'] + exposure['SHORT'] for exposure in sector_exposure.values()])
    if total_exp > 0:
        for sec, exposure in sector_exposure.items():
            sec_total = exposure['LONG'] + exposure['SHORT']
            if sec_total > 0:
                pct = sec_total / total_exp * 100
                net_pct = (exposure['LONG'] - exposure['SHORT']) / sec_total * 100
                direction = "🟢多頭" if net_pct > 10 else "🔴空頭" if net_pct < -10 else "⚪中性"
                details = []
                if exposure['LONG'] > 0: details.append(f"多:{exposure['LONG']/sec_total*100:.0f}%")
                if exposure['SHORT'] > 0: details.append(f"空:{exposure['SHORT']/sec_total*100:.0f}%")
                heatmap_str += f"   - {sec}: {pct:.1f}% {direction} ({', '.join(details)})\n"
    else:
        heatmap_str = "   - 無隔夜持倉\n"

    report = f"📊 **【Lesley 每日結算報告 {old_date}】**\n\n"
    report += f"💰 **日初/終權益**：{start_equity:.2f} / {end_equity:.2f} U\n"
    report += f"📈 **日淨損益**：{net_pnl:.2f} U ({net_pnl/start_equity*100:.2f}%)\n\n"
    report += f"⚔️ **總交易數**：{total_trades} 筆\n"
    report += f"🏆 **日勝率**：{win_rate:.1f}%\n"
    report += f"🟢 **總毛利**：+{gross_profit:.2f} U\n"
    report += f"🔴 **總毛損**：{gross_loss:.2f} U\n"
    report += f"💸 **累計手續費(估)**：{total_reconciled_fee:.2f} U\n\n"
    report += f"🗺️ **板塊留倉熱力圖**：\n{heatmap_str}"

    send_tg_msg(report)
    report_data = {"date": old_date, "net_pnl": net_pnl, "win_rate": win_rate, "total_trades": total_trades, "end_equity": end_equity}
    ledger.setdefault("daily_reports", []).append(report_data)

    if len(ledger["daily_reports"]) > BotConfig.MAX_REPORT_DAYS:
        ledger["daily_reports"] = ledger["daily_reports"][-BotConfig.MAX_REPORT_DAYS:]
    generate_html_dashboard(ledger)

def check_daily_reset(ledger, tw_now, total_equity):
    today_str = tw_now.strftime("%Y-%m-%d")
    report_data = None
    if ledger.get("current_date") != today_str:
        old_date = ledger.get("current_date")
        if old_date:
            report_data = (old_date, ledger.get("daily_start_equity", total_equity), total_equity)
        ledger["current_date"] = today_str
        ledger["daily_realized_pnl"] = 0.0
        ledger["daily_kill_switch"] = False
        ledger["daily_trades_count"] = 0
        ledger["daily_start_equity"] = total_equity if total_equity > 0 else 1000.0
        log_message(f"Daily trackers reset. Start equity anchored at {ledger['daily_start_equity']:.2f}")
    return report_data

def save_ledger(ledger):
    tmp_path = BotConfig.REAL_LEDGER_FILE + ".tmp"
    try:
        with open(tmp_path, "w") as f: json.dump(ledger, f, indent=2)
        os.replace(tmp_path, BotConfig.REAL_LEDGER_FILE)
    except Exception as e: log_message(f"🚨 致命錯誤：無法寫入 Ledger: {e}")

@retry_api(max_retries=3)
def execute_and_reconcile_exit(exchange, symbol, order_id, since=None):
    time.sleep(1.5)
    trades = exchange.fetch_my_trades(symbol, limit=50, since=since)
    matched_trades = [t for t in trades if str(t['info'].get('orderId')) == str(order_id)]
    if not matched_trades: raise Exception("Trades not found for reconciliation.")
    exact_realized_pnl = sum([float(t['info'].get('realizedPnl', 0)) for t in matched_trades])
    exact_fee = sum([float(t.get('fee', {}).get('cost', 0)) for t in matched_trades])
    return exact_realized_pnl, exact_fee, exact_realized_pnl - exact_fee

def process_telegram_commands(ledger, creds, total_equity=0.0):
    bot_token = creds.get("telegram_bot_token")
    if not bot_token: return False
    try:
        offset = ledger.get("last_tg_update_id", 0) + 1
        url = f"https://api.telegram.org/bot{bot_token}/getUpdates?offset={offset}&timeout=5"
        resp = requests.get(url, timeout=10)
        data = resp.json()
        if not data.get("ok") or not data.get("result"): return False

        status_requested = False
        ctrl = {}
        if os.path.exists(BotConfig.CONTROL_FILE):
            with open(BotConfig.CONTROL_FILE, 'r') as f: ctrl = json.load(f)

        for update in data["result"]:
            ledger["last_tg_update_id"] = update["update_id"]
            if "message" not in update or "text" not in update["message"]: continue

            text = update["message"]["text"].strip().lower()
            if text == "/killall":
                ctrl["killall"] = True
                log_message("TG Command Received: /killall")
            elif text == "/pause":
                ctrl["pause"] = True
                send_tg_msg("⏸️ 指令接收：系統已暫停建倉。")
            elif text == "/resume":
                ctrl["pause"] = False
                send_tg_msg("▶️ 指令接收：系統已恢復建倉。")
            elif text == "/status":
                status_requested = True

        with open(BotConfig.CONTROL_FILE, 'w') as f: json.dump(ctrl, f)
        save_ledger(ledger)

        if status_requested:
            report = f"🔎 **【Lesley 即時狀態回報】**\n\n"
            report += f"💰 **即時權益**：{total_equity:.2f} U\n"
            report += f"🛑 **今日淨損益**：{ledger.get('daily_realized_pnl', 0.0):.2f} U\n"
            report += f"⏸️ **暫停狀態**：{'是' if ctrl.get('pause', False) else '否'}\n"
            report += f"📦 **持倉數量**：多單 {len(ledger.get('holdings', {}))} | 空單 {len(ledger.get('shorts', {}))}\n"
            send_tg_msg(report)

    except Exception as e: pass
    return False

def check_external_override(ex, ledger):
    if not os.path.exists(BotConfig.CONTROL_FILE): return False
    try:
        with open(BotConfig.CONTROL_FILE, 'r') as f: ctrl = json.load(f)
        if ctrl.get("killall", False):
            log_message("🚨 偵測到 KILLALL 指令，啟動全平倉！")
            for side_key in ["holdings", "shorts"]:
                closed_coins = []
                for coin, data in ledger.get(side_key, {}).items():
                    try:
                        symbol = data['symbol']
                        qty = float(ex.amount_to_precision(symbol, abs(data['amount'])))
                        create_order_safe(ex, symbol, 'market', 'sell' if data['side'].lower() == 'long' else 'buy', qty, None, {'reduceOnly': True})
                        log_message(f"💥 Killall: Closed {symbol}")
                        closed_coins.append(coin)
                    except Exception as e: log_message(f"Killall error on {coin}: {e}")
                for coin in closed_coins:
                    del ledger[side_key][coin]

            ctrl["killall"], ctrl["pause"] = False, True
            with open(BotConfig.CONTROL_FILE, 'w') as f: json.dump(ctrl, f)
            save_ledger(ledger); send_tg_msg("🚨 **KILLALL 執行完畢**\n所有倉位已市價清算，系統進入暫停模式。")
            return True
        if ctrl.get("pause", False):
            log_message("⏸️ 系統處於暫停狀態。")
            return True
    except Exception as e: log_message(f"Control file error: {e}")
    return False

# ==========================================
# 4. 主迴圈 (Main Trading Engine)
# ==========================================
def run_trading():
    lock_file_path = BotConfig.REAL_LEDGER_FILE + ".lock"

    try:
        with SystemLock(lock_file_path):
            if not os.path.exists(BotConfig.REAL_LEDGER_FILE): return
            try:
                with open(BotConfig.REAL_LEDGER_FILE, "r") as f: ledger = json.load(f)
            except json.JSONDecodeError as e:
                msg = f"🚨 CRITICAL: Ledger JSON 損毀: {e}"
                log_message(msg); send_tg_msg(msg); return
            except Exception as e: log_message(f"🚨 CRITICAL: Ledger 讀取未知錯誤: {e}"); return

            for key in ["holdings", "shorts", "history", "daily_reports"]:
                if key not in ledger: ledger[key] = {} if key not in ["history", "daily_reports"] else []
            for key, def_val in [("consecutive_losses_long", 0), ("consecutive_losses_short", 0), ("peak_equity", 0.0), ("daily_realized_pnl", 0.0), ("daily_kill_switch", False), ("daily_trades_count", 0), ("daily_start_equity", 1000.0), ("last_tg_update_id", 0)]:
                if key not in ledger: ledger[key] = def_val
            ledger.setdefault("monthly_stats", {"month": "", "pnl": 0.0, "max_dd": 0.0, "peak_pnl": 0.0, "running_pnl": 0.0})

            try:
                with open(BotConfig.CREDENTIALS_FILE, "r") as f: creds = json.load(f)
            except Exception as e:
                log_message(f"🚨 CRITICAL: Credentials Load Error: {e}"); return

            ex = ccxt.binance({'apiKey': creds['api_key'], 'secret': creds['secret_key'], 'enableRateLimit': True, 'options': {'defaultType': 'future'}})

            adjusted_risk_pct = BotConfig.BASE_RISK_PER_TRADE_PCT
            max_applied_risk_pct = None
            btc_trend = "UNKNOWN"
            btc_adx_str = "N/A"
            regime_multiplier = 1.0
            avg_portfolio_corr = 0.0
            tw_now = datetime.now(timezone(timedelta(hours=8)))
            pending_daily_report_data = None
            drawdown_factor = 1.0

            cutoff_date = (tw_now - timedelta(days=90)).strftime("%Y-%m-%d %H:%M:%S")
            ledger["history"] = [h for h in ledger["history"] if h["time"] >= cutoff_date]

            try:
                ex.load_markets()
                log_message(f"--- Starting Scan v{BotConfig.VERSION} at {tw_now.strftime('%H:%M:%S')} ---")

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
                    pending_daily_report_data = check_daily_reset(ledger, tw_now, total_equity)
                    process_telegram_commands(ledger, creds, total_equity)
                    if check_external_override(ex, ledger): return

                    if ledger["daily_realized_pnl"] <= -ledger["daily_start_equity"] * BotConfig.MAX_DAILY_LOSS_PCT and not ledger["daily_kill_switch"]:
                        ledger["daily_kill_switch"] = True
                        save_ledger(ledger); send_tg_msg(f"🚨 **DAILY KILL SWITCH 觸發** 🚨\n單日虧損達 {BotConfig.MAX_DAILY_LOSS_PCT*100:.1f}%，今日暫停新進場。")

                    if total_equity > ledger["peak_equity"]: ledger["peak_equity"] = total_equity
                    dd_pct = (ledger["peak_equity"] - total_equity) / ledger["peak_equity"] if ledger["peak_equity"] > 0 else 0
                    drawdown_factor = max(0.5, 1.0 - (dd_pct - 0.15) * 2) if dd_pct > 0.15 else 1.0

                except Exception as e:
                    log_message(f"Balance Sync Error: {e}"); return

                for direction in ['long', 'short']:
                    pause_key = f"pause_until_{direction}"
                    if ledger.get(pause_key):
                        pause_time = datetime.strptime(ledger[pause_key], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone(timedelta(hours=8)))
                        if tw_now >= pause_time:
                            del ledger[pause_key]
                            save_ledger(ledger)
                            send_tg_msg(f"🟢 {direction.upper()} 方向冷靜期結束，恢復建倉。")

                exits_executed, trades_executed, near_misses = [], [], []
                market_cache = {}
                btc_filter_msg = ""
                btc_adx_str = "N/A"
                btc_trend = "UNKNOWN"
                current_portfolio_risk = 0.0
                avg_portfolio_corr = 0.0

                log_message("Prefetching market data for Exit Guard & Monitoring...")
                for sym in SYMBOLS:
                    market_cache[sym] = {'30m': get_indicators(ex, sym, '30m'), '4h': get_indicators(ex, sym, '4h', limit=300)}
                    time.sleep(0.15)

                btc_data = market_cache.get('BTC/USDT', {}).get('4h')
                btc_24h_ret = 0.0

                if isinstance(btc_data, tuple) and len(btc_data) == 4 and btc_data[1] is not None:
                    _, btc_closed, btc_prev, btc_df = btc_data

                    if len(btc_df) >= 6:
                        btc_24h_ret = (btc_df['close'].iloc[-1] - btc_df['close'].iloc[-6]) / btc_df['close'].iloc[-6]

                    is_long_struct = btc_closed['close'] > btc_closed['ema20'] > btc_closed['ema50']
                    is_short_struct = btc_closed['close'] < btc_closed['ema20'] < btc_closed['ema50']

                    macd_improving = btc_closed['macd_hist'] > btc_prev['macd_hist']
                    macd_worsening = btc_closed['macd_hist'] < btc_prev['macd_hist']
                    rsi_bouncing = btc_closed['rsi'] > btc_prev['rsi'] and btc_prev['rsi'] < 40
                    rsi_rejecting = btc_closed['rsi'] < btc_prev['rsi'] and btc_prev['rsi'] > 60

                    if is_long_struct:
                        if macd_worsening or rsi_rejecting:
                            btc_trend = "NEUTRAL"
                            btc_filter_msg = "⚠️ BTC 均線偏多，但動能衰竭，風險降至 75%。"
                        else:
                            btc_trend = "LONG"
                    elif is_short_struct:
                        if macd_improving or rsi_bouncing:
                            btc_trend = "NEUTRAL"
                            btc_filter_msg = "⚠️ BTC 均線偏空，但底部動能反轉，風險降至 75%。"
                        else:
                            btc_trend = "SHORT"
                    else:
                        btc_trend = "NEUTRAL"
                        btc_filter_msg = "⚠️ BTC 中性震盪，風險降至 75% 繼續交易。"

                    if btc_trend == "NEUTRAL":
                        regime_multiplier = 0.75
                    elif btc_trend == "UNKNOWN":
                        regime_multiplier = 0.40

                    btc_adx_str = f"{btc_closed.get('adx', 0):.2f}"
                    btc_atr_sma20 = btc_df['atr'].rolling(20).mean().iloc[-2]

                    if pd.notna(btc_atr_sma20) and btc_closed['atr'] > btc_atr_sma20 * 1.5:
                        regime_multiplier = min(regime_multiplier, 0.5)
                        btc_filter_msg = f"🌪️ 市場波動劇烈，縮減至 50% 風險。"
                    elif btc_closed.get('adx', 0) < 18 and btc_trend != "UNKNOWN":
                        regime_multiplier = min(regime_multiplier, 0.5)
                        btc_filter_msg = f"⚠️ BTC 盤整中 (ADX={btc_adx_str})，風險降至 50% 並觀望。"
                else:
                    log_message("BTC data invalid. Trend set to UNKNOWN.")
                    btc_trend = "UNKNOWN"
                    regime_multiplier = 0.40
                    btc_filter_msg = "⚠️ BTC 數據遺失，啟動盲開模式 (風險降至 40%)。"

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

                            data['highest_price'] = max(data.get('highest_price', curr_price), curr_price)
                            data['lowest_price'] = min(data.get('lowest_price', curr_price), curr_price)

                            if 'trailing_stop' not in data:
                                data['trailing_stop'] = entry_price - (2 * entry_atr) if side == 'long' else entry_price + (2 * entry_atr)

                            profit_side = (curr_price > entry_price) if side == 'long' else (curr_price < entry_price)
                            atr_distance = abs(curr_price - entry_price) / entry_atr if entry_atr > 0 else 0

                            breakeven_triggered = data.get('breakeven_set', False)
                            if profit_side and atr_distance >= 1.0 and entry_atr > 0 and not breakeven_triggered:
                                old_ts = data['trailing_stop']
                                be_buffer = entry_atr * 0.2
                                if side == 'long': 
                                    data['trailing_stop'] = max(old_ts, entry_price - be_buffer)
                                else: 
                                    data['trailing_stop'] = min(old_ts, entry_price + be_buffer)
                                data['breakeven_set'] = True
                                log_message(f"🛡️ {coin} 已達 1x ATR 獲利，啟動柔性保本 (停損鎖定於 {data['trailing_stop']:.4f})")

                            if side == 'long': 
                                data['trailing_stop'] = max(data['trailing_stop'], data['highest_price'] - (2 * closed_k['atr']))
                            else: 
                                data['trailing_stop'] = min(data['trailing_stop'], data['lowest_price'] + (2 * closed_k['atr']))

                            unrealized_pnl = (((curr_price - entry_price) / entry_price) if side == 'long' else ((entry_price - curr_price) / entry_price)) * (entry_price * abs(data['amount']))
                            if (unrealized_pnl / total_equity) <= -BotConfig.MAX_SINGLE_CUTOFF_PCT:
                                should_exit_full, reason = True, f"🚨 絕對防爆線 (損失逾權益 {BotConfig.MAX_SINGLE_CUTOFF_PCT*100:.1f}%)"

                            entry_time = datetime.strptime(data["time"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone(timedelta(hours=8)))
                            hold_hours = (tw_now - entry_time).total_seconds() / 3600
                            dynamic_hold_limit = BotConfig.MAX_HOLD_HOURS
                            if profit_side and closed_k.get('adx', 0) > 25: dynamic_hold_limit *= 1.5

                            initial_hard_stop = float(data.get('initial_hard_stop', entry_price - (2 * entry_atr * BotConfig.SLIPPAGE_BUFFER) if side == 'long' else entry_price + (2 * entry_atr * BotConfig.SLIPPAGE_BUFFER)))

                            if not should_exit_full and entry_atr > 0:
                                if side == 'long' and curr_price <= initial_hard_stop: should_exit_full, reason = True, "🚨 模型硬止損 (防線擊穿)"
                                elif side == 'short' and curr_price >= initial_hard_stop: should_exit_full, reason = True, "🚨 模型硬止損 (防線擊穿)"

                            if not should_exit_full and hold_hours > dynamic_hold_limit:
                                deposit_str = f"⏳ 時間停損 (逾 {dynamic_hold_limit:.0f}h 未突破)"
                                should_exit_full, reason = True, deposit_str

                            if not should_exit_full and not should_exit_half and not partial_closed:
                                if profit_side and atr_distance >= 1.5 and entry_atr > 0:
                                    should_exit_half, reason = True, "🎯 獲利 1.5x ATR 減倉"

                            entry_mode = data.get("entry_mode", "REVERSION")
                            
                            if entry_mode == "BREAKOUT" or entry_mode == "NEUTRAL_REVERSION":
                                bounce_half_limit = BotConfig.STRUCTURE_BOUNCE_HOURS_HALF * 2
                                bounce_full_limit = BotConfig.STRUCTURE_BOUNCE_HOURS_FULL * 2
                            else:
                                bounce_half_limit = BotConfig.STRUCTURE_BOUNCE_HOURS_HALF
                                bounce_full_limit = BotConfig.STRUCTURE_BOUNCE_HOURS_FULL

                            if not should_exit_full and not should_exit_half:
                                if hold_hours >= bounce_full_limit and not profit_side:
                                    should_exit_full, reason = True, f"⏳ 結構徹底失效 ({bounce_full_limit}h 全平)"
                                elif hold_hours >= bounce_half_limit and not profit_side and not partial_closed:
                                    should_exit_half, reason = True, f"⏳ 結構初步失效 ({bounce_half_limit}h 減倉)"

                            if not should_exit_full and not should_exit_half and partial_closed:
                                if side == 'long' and curr_price <= data['trailing_stop']: should_exit_full, reason = True, "📉 ATR 移動停利"
                                elif side == 'short' and curr_price >= data['trailing_stop']: should_exit_full, reason = True, "📉 ATR 移動停利"

                            if should_exit_full:
                                try:
                                    exit_qty = float(ex.amount_to_precision(symbol, abs(data['amount'])))
                                    order = create_order_safe(ex, symbol, 'market', 'sell' if side == 'long' else 'buy', exit_qty, None, {'reduceOnly': True})
                                    exit_timestamp = int((time.time() - 300) * 1000)

                                    default_prepaid = (entry_price * exit_qty) * BotConfig.MAKER_FEE_RATE 
                                    remaining_entry_fee = data.get('prepaid_entry_fee', default_prepaid) - data.get('used_entry_fee', 0.0)

                                    funding_direction = 1 if side == 'long' else -1
                                    est_funding_cost = max(0.0, (entry_price * exit_qty) * BotConfig.EST_FUNDING_FEE_PER_8H * (hold_hours / 8.0) * funding_direction)

                                    try:
                                        exact_realized_pnl, exact_fee, _ = execute_and_reconcile_exit(ex, symbol, order['id'], since=exit_timestamp)
                                        net_u_pnl = exact_realized_pnl - exact_fee - remaining_entry_fee - est_funding_cost
                                    except Exception as rec_err:
                                        log_message(f"Reconciliation Failed: {rec_err}")
                                        actual_exit_price = order.get('average') or curr_price
                                        gross_u_pnl = (((actual_exit_price - entry_price) / entry_price) if side == 'long' else ((entry_price - actual_exit_price) / entry_price)) * (entry_price * exit_qty)
                                        exit_fee = (actual_exit_price * exit_qty) * BotConfig.TAKER_FEE_RATE
                                        net_u_pnl = gross_u_pnl - exit_fee - remaining_entry_fee - est_funding_cost

                                    total_trade_pnl = data.get("realized_pnl", 0.0) + net_u_pnl
                                    ledger["daily_realized_pnl"] += net_u_pnl

                                    loss_key = f"consecutive_losses_{side}"
                                    if total_trade_pnl < 0: 
                                        ledger[loss_key] = ledger.get(loss_key, 0) + 1
                                    else: 
                                        ledger[loss_key] = 0

                                    if ledger[loss_key] >= BotConfig.DIR_CONSECUTIVE_LOSSES:
                                        pause_time_str = (tw_now + timedelta(hours=BotConfig.DIR_PAUSE_HOURS)).strftime("%Y-%m-%d %H:%M:%S")
                                        ledger[f"pause_until_{side}"] = pause_time_str
                                        ledger[loss_key] = 0 
                                        send_tg_msg(f"❄️ **方向性冷卻觸發 ({side.upper()})** ❄️\n"
                                                    f"原因：連續虧損達 {BotConfig.DIR_CONSECUTIVE_LOSSES} 筆\n"
                                                    f"暫停 {side.upper()} 建倉至：{pause_time_str}\n\n"
                                                    f"🛡️ 狀態：反向建倉不受影響，出場守衛持續運作。")
                                        save_ledger(ledger)

                                    ledger["history"].append({
                                        "action": "EXIT", "coin": coin, "side": side.upper(), 
                                        "net_realized_usdt": net_u_pnl, "total_trade_pnl": total_trade_pnl, 
                                        "reason": reason, "time": tw_now.strftime("%Y-%m-%d %H:%M:%S"),
                                        "hold_hours": round(hold_hours, 1),
                                        "entry_mode": data.get("entry_mode", "UNKNOWN"),
                                        "entry_adx_4h": data.get("entry_adx_4h"),
                                        "entry_vol_ratio_30m": data.get("entry_vol_ratio_30m"),
                                        "entry_rs": data.get("entry_rs"),
                                        "entry_score": data.get("score"),
                                        "used_market_order": data.get("used_market_order", False) # 💡 V32.4
                                    })
                                    exits_executed.append(f"🔴 [清倉] {coin} ({side.upper()})\n   - 尾倉淨損益：{net_u_pnl:.2f} U\n   - 該筆總結：{total_trade_pnl:.2f} U")
                                except Exception as e: log_message(f"Exit Failed {coin}: {e}"); remaining[coin] = data

                            elif should_exit_half:
                                try:
                                    half_qty = float(ex.amount_to_precision(symbol, abs(data['amount']) / 2))
                                    order = create_order_safe(ex, symbol, 'market', 'sell' if side == 'long' else 'buy', half_qty, None, {'reduceOnly': True})
                                    exit_timestamp = int((time.time() - 300) * 1000)

                                    default_prepaid = (entry_price * float(data['amount'])) * BotConfig.MAKER_FEE_RATE
                                    prepaid_fee = data.get('prepaid_entry_fee', default_prepaid)
                                    allocated_entry_fee = (prepaid_fee - data.get('used_entry_fee', 0.0)) * (half_qty / float(abs(data['amount'])))

                                    funding_direction = 1 if side == 'long' else -1
                                    est_funding_cost = max(0.0, (entry_price * half_qty) * BotConfig.EST_FUNDING_FEE_PER_8H * (hold_hours / 8.0) * funding_direction)

                                    try:
                                        exact_realized_pnl, exact_fee, _ = execute_and_reconcile_exit(ex, symbol, order['id'], since=exit_timestamp)
                                        net_u_pnl_h = exact_realized_pnl - exact_fee - allocated_entry_fee - est_funding_cost
                                        data['accumulated_reconciled_fee'] = data.get('accumulated_reconciled_fee', 0.0) + exact_fee + allocated_entry_fee + est_funding_cost
                                    except Exception as rec_err:
                                        log_message(f"Half Exit Recon Failed: {rec_err}")
                                        actual_exit_price = order.get('average') or curr_price
                                        gross_u_pnl_h = (((actual_exit_price - entry_price) / entry_price) if side == 'long' else ((entry_price - actual_exit_price) / entry_price)) * (entry_price * half_qty)
                                        exit_fee_h = (actual_exit_price * half_qty) * BotConfig.TAKER_FEE_RATE
                                        net_u_pnl_h = gross_u_pnl_h - exit_fee_h - allocated_entry_fee - est_funding_cost
                                        data['accumulated_reconciled_fee'] = data.get('accumulated_reconciled_fee', 0.0) + exit_fee_h + allocated_entry_fee + est_funding_cost

                                    new_amount = abs(data['amount']) - half_qty
                                    data['amount'] = float(ex.amount_to_precision(symbol, new_amount))
                                    
                                    data['partial_closed'] = True
                                    data['used_entry_fee'] = data.get('used_entry_fee', 0.0) + allocated_entry_fee
                                    data['realized_pnl'] = data.get('realized_pnl', 0.0) + net_u_pnl_h
                                    data['breakeven_set'] = data.get('breakeven_set', False)
                                    
                                    data['highest_price'] = curr_price
                                    data['lowest_price'] = curr_price
                                    
                                    ledger["daily_realized_pnl"] += net_u_pnl_h
                                    
                                    ledger["history"].append({
                                        "action": "PARTIAL_EXIT", "coin": coin, "side": side.upper(), 
                                        "net_realized_usdt": net_u_pnl_h, 
                                        "total_trade_pnl": data['realized_pnl'], 
                                        "reason": reason, "time": tw_now.strftime("%Y-%m-%d %H:%M:%S"),
                                        "hold_hours": round(hold_hours, 1),
                                        "entry_mode": data.get("entry_mode", "UNKNOWN"),
                                        "entry_adx_4h": data.get("entry_adx_4h"),
                                        "entry_vol_ratio_30m": data.get("entry_vol_ratio_30m"),
                                        "entry_rs": data.get("entry_rs"),
                                        "entry_score": data.get("score"),
                                        "used_market_order": data.get("used_market_order", False) # 💡 V32.4
                                    })

                                    remaining[coin] = data
                                    exits_executed.append(f"🟠 [{reason}] {coin} ({side.upper()})\n    - 淨落袋：{net_u_pnl_h:.2f} USDT")
                                except Exception as e: log_message(f"Half Exit Failed {coin}: {e}"); remaining[coin] = data
                            else: remaining[coin] = data
                        except Exception as e: log_message(f"Guard Error ({coin}): {e}"); remaining[coin] = data
                    ledger[side_key] = remaining

                # ==========================================
                # 6. 進場掃描 (Entry Scan - Limit Order Maker)
                # ==========================================
                returns_cache = {}
                current_portfolio_risk, avg_portfolio_corr, _ = calculate_covariance_portfolio_risk(ledger, ex, returns_cache, total_equity, market_cache)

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

                pending_entry_orders = []

                if ledger.get("daily_kill_switch", False):
                    log_message("Daily Kill Switch active. Skipping entries.")
                elif ledger.get("daily_trades_count", 0) >= BotConfig.MAX_DAILY_TRADES:
                    log_message("Max daily trades reached. Skipping entries.")
                else:
                    for symbol in SYMBOLS:
                        try:
                            coin = symbol.split('/')[0]
                            target_sector = get_sector(symbol)

                            if len(ledger.get("holdings", {})) + len(ledger.get("shorts", {})) + len(pending_entry_orders) >= BotConfig.MAX_CONCURRENT_TRADES: break
                            if target_sector != 'UNKNOWN' and sector_counts[target_sector] >= BotConfig.MAX_TRADES_PER_SECTOR: continue
                            if current_fut_free < BotConfig.MIN_USDT_RESERVE: break
                            if coin in ledger["holdings"] or coin in ledger["shorts"]: continue

                            fr_data = funding_rates.get(symbol, {}) if isinstance(funding_rates, dict) else {}
                            funding_rate = float(fr_data.get('fundingRate') or fr_data.get('info', {}).get('lastFundingRate') or 0.0)

                            data_4h = market_cache.get(symbol, {}).get('4h')
                            if not isinstance(data_4h, tuple) or len(data_4h) != 4 or data_4h[1] is None: continue
                            _, closed_4h, _, df_4h = data_4h

                            c_adx = closed_4h['adx'] if 'adx' in df_4h.columns else 0.0
                            prev_adx = df_4h['adx'].iloc[-2] if (len(df_4h) > 1 and 'adx' in df_4h.columns) else np.nan
                            
                            trend_4h = "LONG" if closed_4h['close'] > closed_4h['ema20'] > closed_4h['ema50'] else ("SHORT" if closed_4h['close'] < closed_4h['ema20'] < closed_4h['ema50'] else "NEUTRAL")

                            adx_4h_bonus = 10 if c_adx >= 25 else (5 if c_adx >= 18 else (-10 if c_adx < 15 else 0))

                            data_30m = market_cache.get(symbol, {}).get('30m')
                            if not isinstance(data_30m, tuple) or len(data_30m) != 4 or data_30m[1] is None: continue

                            _, closed_k, prev_k, df_30m = data_30m
                            prev2_k = df_30m.iloc[-4]
                            
                            bullish_div, bearish_div = detect_divergence(df_30m)
                            
                            realtime_price = tickers[symbol]['last'] if symbol in tickers else closed_k['close']

                            sym_24h_ret = 0.0
                            if len(df_4h) >= 6:
                                sym_24h_ret = (df_4h['close'].iloc[-1] - df_4h['close'].iloc[-6]) / df_4h['close'].iloc[-6]
                            rs_value = sym_24h_ret - btc_24h_ret

                            vwap_val = closed_k.get('vwap', np.nan)
                            vwap_slope = closed_k.get('vwap_slope', 0.0) if pd.notna(closed_k.get('vwap_slope', np.nan)) else 0.0

                            price_above_vwap = pd.notna(vwap_val) and realtime_price > vwap_val
                            price_below_vwap = pd.notna(vwap_val) and realtime_price < vwap_val
                            vwap_rising = vwap_slope > 0.0015
                            vwap_falling = vwap_slope < -0.0015

                            is_near_support = (closed_k['support_zone'] * 1.005 <= realtime_price <= closed_k['support_zone'] * 1.020) and (closed_k['rsi'] > prev_k['rsi'])
                            is_near_resistance = (closed_k['resistance_zone'] * 0.980 <= realtime_price <= closed_k['resistance_zone'] * 0.995) and (closed_k['rsi'] < prev_k['rsi'])

                            rsi_oversold_threshold = 46 if btc_trend == "LONG" else 40
                            rsi_hook_up = closed_k['rsi'] > prev_k['rsi'] and prev_k['rsi'] < prev2_k['rsi'] and prev_k['rsi'] < rsi_oversold_threshold
                            
                            rsi_overbought_threshold = 54 if btc_trend == "SHORT" else 60
                            rsi_hook_down = closed_k['rsi'] < prev_k['rsi'] and prev_k['rsi'] > prev2_k['rsi'] and prev_k['rsi'] > rsi_overbought_threshold

                            bb_lower_val = closed_k.get('bb_lower', np.nan)
                            bb_upper_val = closed_k.get('bb_upper', np.nan)
                            bb_oversold = pd.notna(bb_lower_val) and realtime_price < bb_lower_val
                            bb_overbought = pd.notna(bb_upper_val) and realtime_price > bb_upper_val

                            ema20_val = closed_k['ema20']
                            atr_val = closed_k['atr']
                            is_ema20_resistance = (realtime_price >= ema20_val - 0.6 * atr_val) and (realtime_price <= ema20_val + 0.6 * atr_val)

                            pinbar_bull = closed_k.get('pinbar_bull', False)
                            pinbar_bear = closed_k.get('pinbar_bear', False)
                            engulfing_bull = closed_k.get('engulfing_bull', False)
                            engulfing_bear = closed_k.get('engulfing_bear', False)

                            candle_range = closed_k['high'] - closed_k['low'] + 1e-9
                            upper_wick_ratio = (closed_k['high'] - max(closed_k['open'], closed_k['close'])) / candle_range
                            lower_wick_ratio = (min(closed_k['open'], closed_k['close']) - closed_k['low']) / candle_range
                            not_shooting_star = upper_wick_ratio < 0.4
                            not_hammer = lower_wick_ratio < 0.4

                            vol_sma20_val = closed_k.get('vol_sma20', np.nan)
                            vol_breakout = pd.notna(vol_sma20_val) and closed_k['volume'] > (vol_sma20_val * 2.0)
                            
                            vol_ratio = (closed_k['volume'] / vol_sma20_val) if pd.notna(vol_sma20_val) and vol_sma20_val > 0 else 0.0

                            max_chase_dist = atr_val * 1.5
                            chasing_too_far_up = realtime_price > (closed_k['resistance_zone'] + max_chase_dist)
                            chasing_too_far_down = realtime_price < (closed_k['support_zone'] - max_chase_dist)

                            prev_breakout_up = (prev_k['close'] > prev_k['resistance_zone']) and pd.notna(prev_k.get('vol_sma20')) and (prev_k['volume'] > prev_k['vol_sma20'] * 2.0)
                            pullback_up_valid = (closed_k['close'] <= prev_k['high']) and (closed_k['close'] >= closed_k['resistance_zone'])
                            price_breakout_up = prev_breakout_up and pullback_up_valid and not_shooting_star and not chasing_too_far_up

                            prev_breakout_down = (prev_k['close'] < prev_k['support_zone']) and pd.notna(prev_k.get('vol_sma20')) and (prev_k['volume'] > prev_k['vol_sma20'] * 2.0)
                            pullback_down_valid = (closed_k['close'] >= prev_k['low']) and (closed_k['close'] <= closed_k['support_zone'])
                            price_breakout_down = prev_breakout_down and pullback_down_valid and not_hammer and not chasing_too_far_down

                            adx_surging = c_adx > 25 and pd.notna(prev_adx) and c_adx > prev_adx
                            adx_30m = closed_k.get('adx', 0)
                            
                            adx_score_bonus = 0
                            if adx_30m >= 25: adx_score_bonus = 15
                            elif adx_30m >= 18: adx_score_bonus = 5
                            elif adx_30m < 15: adx_score_bonus = -15

                            reversion_score, breakout_score = 0, 0
                            reversion_reasons, breakout_reasons = [], []
                            candidate_side_rev, candidate_side_brk = None, None

                            btc_short_exception_long = (btc_trend == "SHORT" and rs_value > 0.05 and bullish_div and trend_4h != "SHORT")
                            btc_long_exception_short = (btc_trend == "LONG" and rs_value < -0.05 and bearish_div and trend_4h != "LONG")

                            if trend_4h == "NEUTRAL" and btc_trend == "NEUTRAL":
                                neutral_threshold = 70
                                if (is_near_support or bb_oversold) and bullish_div and rsi_hook_up:
                                    reversion_score += 40
                                    reversion_reasons.append("🎯 震盪底部三重共振")
                                    if closed_k['support_touches'] >= 3: reversion_score += 15
                                    obv_bull_recent = df_30m['obv_price_div_bull'].iloc[-3:].any()
                                    if obv_bull_recent: reversion_score += 15
                                    if reversion_score >= neutral_threshold:
                                        candidate_side_rev = "LONG"
                                        
                                elif (is_near_resistance or is_ema20_resistance or bb_overbought) and bearish_div and rsi_hook_down:
                                    reversion_score += 40
                                    reversion_reasons.append("🎯 震盪頂部三重共振")
                                    if closed_k['resistance_touches'] >= 2: reversion_score += 15
                                    obv_bear_recent = df_30m['obv_price_div_bear'].iloc[-3:].any()
                                    if obv_bear_recent: reversion_score += 15
                                    if reversion_score >= neutral_threshold:
                                        candidate_side_rev = "SHORT"

                            elif (trend_4h == "LONG" and btc_trend != "SHORT") or btc_short_exception_long:
                                score_threshold_long = 70 if btc_short_exception_long else 55
                                
                                if is_near_support or bb_oversold:
                                    reversion_score += (35 + adx_score_bonus + adx_4h_bonus)
                                    reversion_reasons.append("🧱 支撐/超跌/動能")
                                elif bullish_div:
                                    reversion_score += (25 + adx_4h_bonus)
                                    reversion_reasons.append("📡 RSI看漲背離(獨立)")
                                    
                                if is_near_support or bb_oversold or bullish_div:
                                    if closed_k['close'] > closed_k['ema20']: reversion_score += 10; reversion_reasons.append("📈 趨勢確認")
                                    if closed_k['support_touches'] >= 3: reversion_score += 10; reversion_reasons.append(f"🛡️ 鐵底結構")
                                    if closed_k['macd_hist'] > prev_k['macd_hist']: reversion_score += 10; reversion_reasons.append("🚀 MACD轉強")
                                    
                                    if bullish_div and (is_near_support or bb_oversold): reversion_score += 20; reversion_reasons.append("📡 共振看漲背離")
                                    
                                    obv_bull_recent = df_30m['obv_price_div_bull'].iloc[-3:].any()
                                    if obv_bull_recent: reversion_score += 15; reversion_reasons.append("📦 OBV吃貨背離")
                                    
                                    if rsi_hook_up: reversion_score += 15; reversion_reasons.append("🎣 嚴格RSI勾頭")
                                    
                                    if pinbar_bull or engulfing_bull: reversion_score += 15; reversion_reasons.append("🕯️ 裸K反轉型態")
                                    
                                    if price_above_vwap:
                                        reversion_score += 10; reversion_reasons.append("🐳 VWAP撐盤")
                                        if vwap_rising: reversion_score += 10; reversion_reasons.append("🌊 主力推升")
                                    
                                    if rs_value > 0.03: reversion_score += 20; reversion_reasons.append("🦍 爆發Alpha")
                                    elif rs_value > 0.01: reversion_score += 10; reversion_reasons.append("💪 強勢Alpha")
                                    elif rs_value < -0.02: reversion_score -= 20; reversion_reasons.append("⚠️ 弱勢拖累")
                                    
                                    if funding_rate < -0.001: reversion_score += 10; reversion_reasons.append("💸 資金費率極負 (逆向多)")
                                    
                                    if btc_short_exception_long: reversion_reasons.append("🔥 逆風強勢特例")
                                    
                                    hist_bonus, hist_reason = check_historical_resonance(df_30m, "LONG")
                                    if hist_bonus > 0 and reversion_score >= 35:
                                        reversion_score += hist_bonus
                                        reversion_reasons.append(hist_reason)

                                    if reversion_score >= score_threshold_long: candidate_side_rev = "LONG"

                            elif (trend_4h == "SHORT" and btc_trend != "LONG") or btc_long_exception_short:
                                score_threshold_short = 70 if btc_long_exception_short else 55
                                
                                if is_near_resistance or is_ema20_resistance or bb_overbought:
                                    reversion_score += (35 + adx_score_bonus + adx_4h_bonus)
                                    reversion_reasons.append("🧱 壓力/超漲/動能")
                                elif bearish_div:
                                    reversion_score += (25 + adx_4h_bonus)
                                    reversion_reasons.append("📡 RSI看跌背離(獨立)")
                                    
                                if is_near_resistance or is_ema20_resistance or bb_overbought or bearish_div:
                                    if closed_k['close'] < closed_k['ema20']: reversion_score += 10; reversion_reasons.append("📉 趨勢確認")
                                    if closed_k['resistance_touches'] >= 2: reversion_score += 10; reversion_reasons.append(f"🛡️ 鐵頂結構")
                                    if closed_k['macd_hist'] < prev_k['macd_hist']: reversion_score += 10; reversion_reasons.append("📉 MACD轉弱")
                                    
                                    if bearish_div and (is_near_resistance or is_ema20_resistance or bb_overbought): reversion_score += 20; reversion_reasons.append("📡 共振看跌背離")
                                    
                                    obv_bear_recent = df_30m['obv_price_div_bear'].iloc[-3:].any()
                                    if obv_bear_recent: reversion_score += 15; reversion_reasons.append("📦 OBV出貨背離")
                                    
                                    if rsi_hook_down: reversion_score += 15; reversion_reasons.append("🎣 嚴格RSI勾頭")

                                    if pinbar_bear or engulfing_bear: reversion_score += 15; reversion_reasons.append("🕯️ 裸K反轉型態")

                                    if price_below_vwap:
                                        reversion_score += 10; reversion_reasons.append("🐳 VWAP壓制")
                                        if vwap_falling: reversion_score += 10; reversion_reasons.append("🌊 主力砸盤")
                                    
                                    if rs_value < -0.03: reversion_score += 20; reversion_reasons.append("🦍 暴跌Alpha")
                                    elif rs_value < -0.01: reversion_score += 10; reversion_reasons.append("🩸 弱勢Alpha")
                                    elif rs_value > 0.02: reversion_score -= 20; reversion_reasons.append("⚠️ 抗跌拖累")
                                    
                                    if funding_rate > 0.001: reversion_score += 10; reversion_reasons.append("💸 資金費率過熱 (逆向空)")
                                    
                                    if btc_long_exception_short: reversion_reasons.append("🔥 逆風弱勢特例")
                                    
                                    hist_bonus, hist_reason = check_historical_resonance(df_30m, "SHORT")
                                    if hist_bonus > 0 and reversion_score >= 35:
                                        reversion_score += hist_bonus
                                        reversion_reasons.append(hist_reason)

                                    if reversion_score >= score_threshold_short: candidate_side_rev = "SHORT"

                            if price_breakout_up and trend_4h != "SHORT" and btc_trend != "SHORT":
                                if adx_surging and vol_breakout: 
                                    breakout_score += 60
                                    breakout_reasons.append(f"🚀 真回踩突破 (ADX:{c_adx:.0f}, Vol:{vol_ratio:.1f}x)")
                                    if closed_k['macd_hist'] > prev_k['macd_hist']: breakout_score += 10; breakout_reasons.append("🟢 MACD加持")
                                    if price_above_vwap and vwap_rising: breakout_score += 10
                                    if rs_value > 0.03: breakout_score += 15
                                    elif rs_value > 0.01: breakout_score += 5

                                    if breakout_score >= 65: candidate_side_brk = "LONG" 
                                
                            elif price_breakout_down and trend_4h != "LONG" and btc_trend != "LONG":
                                if adx_surging and vol_breakout:
                                    breakout_score += 60
                                    breakout_reasons.append(f"💥 真回踩跌破 (ADX:{c_adx:.0f}, Vol:{vol_ratio:.1f}x)")
                                    if closed_k['macd_hist'] < prev_k['macd_hist']: breakout_score += 10; breakout_reasons.append("🔴 MACD加持")
                                    if price_below_vwap and vwap_falling: breakout_score += 10
                                    if rs_value < -0.03: breakout_score += 15
                                    elif rs_value < -0.01: breakout_score += 5

                                    if breakout_score >= 65: candidate_side_brk = "SHORT"

                            score, side, reasons = 0, None, []
                            entry_mode = None
                            
                            if candidate_side_brk and candidate_side_rev:
                                if candidate_side_brk != candidate_side_rev:
                                    log_message(f"Signal Conflict Block: {symbol} BRK={candidate_side_brk} REV={candidate_side_rev}")
                                    continue 
                                if breakout_score >= reversion_score:
                                    side, score, reasons, entry_mode = candidate_side_brk, breakout_score, ["⚡ 突破模式"] + breakout_reasons, "BREAKOUT"
                                else:
                                    mode_name = "NEUTRAL_REVERSION" if (trend_4h == "NEUTRAL" and btc_trend == "NEUTRAL") else "REVERSION"
                                    side, score, reasons, entry_mode = candidate_side_rev, reversion_score, ["🛡️ 回歸模式"] + reversion_reasons, mode_name
                            elif candidate_side_brk:
                                side, score, reasons, entry_mode = candidate_side_brk, breakout_score, ["⚡ 突破模式"] + breakout_reasons, "BREAKOUT"
                            elif candidate_side_rev:
                                mode_name = "NEUTRAL_REVERSION" if (trend_4h == "NEUTRAL" and btc_trend == "NEUTRAL") else "REVERSION"
                                side, score, reasons, entry_mode = candidate_side_rev, reversion_score, ["🛡️ 回歸模式"] + reversion_reasons, mode_name

                            if not side and 50 <= max(breakout_score, reversion_score) < 55:
                                miss_score = max(breakout_score, reversion_score)
                                miss_reasons_str = ', '.join(breakout_reasons if breakout_score >= reversion_score else reversion_reasons)
                                
                                if trend_4h == "LONG" or price_breakout_up: miss_side = "LONG"
                                elif trend_4h == "SHORT" or price_breakout_down: miss_side = "SHORT"
                                else: miss_side = "LONG" if (is_near_support or bb_oversold or bullish_div) else "SHORT"
                                
                                miss_msg = f"🔎 NEAR-MISS: {symbol} {miss_side} 總分={miss_score} | 理由: {miss_reasons_str}"
                                log_message(miss_msg)
                                if miss_score >= 52:
                                    near_misses.append(miss_msg)

                            if side:
                                if ledger.get(f"pause_until_{side.lower()}"):
                                    continue

                                if side == "LONG" and funding_rate > BotConfig.MAX_FUNDING_RATE: continue
                                if side == "SHORT" and funding_rate < -BotConfig.MAX_FUNDING_RATE: continue
                                
                                if check_cooldown(coin, side, ledger, tw_now):
                                    continue
                                    
                                market_info = ex.market(symbol)
                                min_notional = market_info.get('limits', {}).get('cost', {}).get('min', 5.0)
                                hybrid_atr = max(closed_k['atr'], closed_4h['atr'] * 0.5)
                                if hybrid_atr <= 0: continue
                                
                                if entry_mode == "BREAKOUT":
                                    if side == "LONG":
                                        struct_sl = closed_k['resistance_zone'] - hybrid_atr 
                                        stop_distance = max(realtime_price - struct_sl, hybrid_atr * 2.2) 
                                    else:
                                        struct_sl = closed_k['support_zone'] + hybrid_atr 
                                        stop_distance = max(struct_sl - realtime_price, hybrid_atr * 2.2)
                                else:
                                    stop_distance = 2 * hybrid_atr * BotConfig.SLIPPAGE_BUFFER
                                    
                                if stop_distance > hybrid_atr * 5:
                                    continue
                                
                                if entry_mode == "REVERSION" or entry_mode == "NEUTRAL_REVERSION":
                                    if side == "LONG":
                                        nearest_resistance = closed_k['resistance_zone']
                                        potential_reward = max(0, nearest_resistance - realtime_price)
                                    else:
                                        nearest_support = closed_k['support_zone']
                                        potential_reward = max(0, realtime_price - nearest_support)
                                    min_rr = max(1.0, 1.2 if score >= 80 else 1.5)
                                else:
                                    potential_reward = hybrid_atr * 3.0
                                    min_rr = max(1.0, 1.3 if score >= 85 else 1.5)

                                if stop_distance > 0 and (potential_reward / stop_distance) < min_rr:
                                    log_message(f"R:R Block ({entry_mode}): {symbol} R:R={potential_reward/stop_distance:.2f} < {min_rr}")
                                    continue
                                    
                                realized_vol = closed_4h['realized_vol'] if 'realized_vol' in closed_4h and pd.notna(closed_4h['realized_vol']) else 0.2
                                raw_vol_scalar = BotConfig.TARGET_ANNUAL_VOL / max(realized_vol, 0.1)
                                vol_scalar = np.clip(raw_vol_scalar, 0.5, 1.0) 
                                
                                neutral_penalty = 0.6 if trend_4h == "NEUTRAL" else 1.0
                                score_multiplier = max(0.55, min(score / 82.0, 1.0)) * neutral_penalty
                                final_risk_pct = min(adjusted_risk_pct * vol_scalar * score_multiplier, BotConfig.MAX_SINGLE_RISK_PCT)
                                max_applied_risk_pct = max(max_applied_risk_pct, final_risk_pct) if max_applied_risk_pct is not None else final_risk_pct
                                
                                risk_usdt = total_equity * final_risk_pct
                                
                                raw_qty = risk_usdt / stop_distance
                                pre_sim_qty = float(ex.amount_to_precision(symbol, raw_qty))
                                pre_sim_notional = pre_sim_qty * realtime_price
                                
                                simulated_port_risk, _, port_vol_scalar = calculate_covariance_portfolio_risk(ledger, ex, returns_cache, total_equity, market_cache, candidate_symbol=symbol, candidate_side=side, candidate_notional=pre_sim_notional)
                                
                                qty = float(ex.amount_to_precision(symbol, raw_qty * port_vol_scalar))
                                actual_notional = qty * realtime_price
                                
                                if realized_vol > 0.6:
                                    lev = 2
                                elif realized_vol > 0.4:
                                    lev = 3 if score >= 75 else 2
                                else:
                                    lev = 4 if score >= 80 else (3 if score >= 65 else 2)
                                    
                                required_margin = actual_notional / lev
                                max_margin = total_equity * BotConfig.MAX_MARGIN_PER_TRADE_PCT
                                
                                if required_margin > max_margin:
                                    required_margin = max_margin
                                    actual_notional = required_margin * lev
                                    qty = float(ex.amount_to_precision(symbol, actual_notional / realtime_price))
                                
                                if actual_notional < min_notional: continue
                                if (current_exposure + actual_notional) / total_equity > BotConfig.MAX_EXPOSURE_RATIO: continue
                                
                                if (simulated_port_risk / total_equity) > BotConfig.MAX_PORTFOLIO_RISK_PCT: 
                                    log_message(f"CVaR Block: {symbol} risk cap exceeded ({simulated_port_risk / total_equity:.3f} > {BotConfig.MAX_PORTFOLIO_RISK_PCT})")
                                    continue 
                                    
                                if required_margin > current_fut_free: continue
                                
                                mmr = 0.004 if target_sector == 'MAJOR' else 0.008
                                actual_entry_price = realtime_price
                                hard_stop_price = actual_entry_price - stop_distance if side == 'LONG' else actual_entry_price + stop_distance
                                
                                est_liq_price = actual_entry_price * (1 - (1/lev) + mmr) if side == 'LONG' else actual_entry_price * (1 + (1/lev) - mmr)
                                if (side == 'LONG' and hard_stop_price <= est_liq_price * 1.015) or (side == 'SHORT' and hard_stop_price >= est_liq_price * 0.985):
                                    log_message(f"Liquidation Block: {symbol} hard stop {hard_stop_price:.4f} too close to est. liq {est_liq_price:.4f}")
                                    continue

                                try:
                                    try:
                                        ex.set_leverage(lev, symbol)
                                    except Exception as lev_e:
                                        if "-2027" not in str(lev_e): log_message(f"Leverage Info: {lev_e}")
                                        
                                    log_message(f"Placing Limit Maker Order for {symbol} ({side}).")
                                    order = create_order_safe(ex, symbol, 'limit', 'buy' if side == "LONG" else 'sell', qty, actual_entry_price, {'reduceOnly': False, 'timeInForce': 'GTC'})
                                    
                                    pending_entry_orders.append({
                                        "symbol": symbol, "coin": coin, "order_id": order['id'], "side": side, "qty": qty,
                                        "target_price": actual_entry_price, "lev": lev, "score": score, "reasons": reasons,
                                        "entry_mode": entry_mode, "hybrid_atr": hybrid_atr, "target_sector": target_sector,
                                        "required_margin": required_margin, "simulated_port_risk": simulated_port_risk,
                                        "actual_notional": actual_notional, "stop_distance": stop_distance,
                                        "c_adx": c_adx, "vol_ratio": vol_ratio, "rs_value": rs_value,
                                        "price_above_vwap": price_above_vwap, "price_below_vwap": price_below_vwap,
                                        "vwap_rising": vwap_rising, "vwap_falling": vwap_falling,
                                        "rsi_short_threshold": rsi_overbought_threshold, "rsi_long_threshold": rsi_oversold_threshold,
                                        "used_market_order": False 
                                    })
                                    
                                    current_portfolio_risk = simulated_port_risk
                                    current_exposure += actual_notional
                                    current_fut_free -= required_margin
                                    sector_counts[target_sector] += 1
                                    
                                except Exception as e: log_message(f"Entry Failed for {symbol}: {e}")
                        except Exception as e: log_message(f"Scan error ({symbol}): {e}")

                if pending_entry_orders:
                    log_message(f"⏳ Waiting {BotConfig.ENTRY_TIMEOUT}s for {len(pending_entry_orders)} pending limit order(s) to fill...")
                    time.sleep(BotConfig.ENTRY_TIMEOUT)
                    
                    for p_order in pending_entry_orders:
                        symbol = p_order['symbol']
                        coin = p_order['coin']
                        side = p_order['side']
                        order_id = p_order['order_id']
                        qty_intended = p_order['qty']
                        
                        try:
                            fetched_order = fetch_order_safe(ex, order_id, symbol)
                            
                            if fetched_order.get('status') in ['open', 'partially_filled']:
                                if p_order['score'] >= 75:
                                    try: 
                                        ex.cancel_order(order_id, symbol)
                                        time.sleep(0.5)
                                        
                                        try:
                                            fresh_bal = fetch_balance_safe(ex)
                                            fresh_free = fresh_bal.get('USDT', {}).get('free', 0.0)
                                            safe_margin = min(p_order['required_margin'], fresh_free * 0.95)
                                            
                                            if safe_margin < p_order['required_margin'] * 0.5:
                                                log_message(f"⚠️ {symbol} Insufficient margin for market order. Skipping.")
                                                continue
                                                
                                            safe_qty = float(ex.amount_to_precision(symbol, (safe_margin * p_order['lev']) / tickers[symbol]['last']))
                                            
                                            order_market = create_order_safe(ex, symbol, 'market', 'buy' if side == "LONG" else 'sell', safe_qty, None, {'reduceOnly': False})
                                            log_message(f"🔄 {symbol} Score {p_order['score']} >= 75. Timeout limit canceled, executed as Market Order (Qty: {safe_qty}).")
                                            fetched_order = fetch_order_safe(ex, order_market['id'], symbol)
                                            p_order['used_market_order'] = True
                                        except Exception as bal_e:
                                            log_message(f"Smart Market Balance Check Failed for {symbol}: {bal_e}")
                                            continue
                                            
                                    except Exception as sm_e:
                                        log_message(f"Smart Market execution failed for {symbol}: {sm_e}")
                                else:
                                    try: 
                                        ex.cancel_order(order_id, symbol)
                                        log_message(f"⏩ {symbol} Limit order timeout (Score {p_order['score']} < 75). Canceled.")
                                    except Exception as c_e: 
                                        log_message(f"Cancel fail: {c_e}")
                                    time.sleep(1)
                                    fetched_order = fetch_order_safe(ex, order_id, symbol)
                            
                            filled_qty = float(fetched_order.get('filled', 0))
                            
                            if filled_qty <= 0:
                                continue
                                
                            actual_entry_price = fetched_order.get('average') or p_order['target_price']
                            final_qty = float(ex.amount_to_precision(symbol, filled_qty))
                            
                            if final_qty < (qty_intended * 0.98): 
                                log_message(f"⚠️ {symbol} Partial Fill: {final_qty}/{qty_intended}. Updating params.")
                                market_info = ex.market(symbol)
                                min_notional = market_info.get('limits', {}).get('cost', {}).get('min', 5.0)
                                
                                if (final_qty * actual_entry_price) < min_notional:
                                    log_message(f"Partial fill too small ({final_qty * actual_entry_price:.2f} < {min_notional}). Closing immediately.")
                                    create_order_safe(ex, symbol, 'market', 'sell' if side == 'LONG' else 'buy', final_qty, None, {'reduceOnly': True})
                                    continue

                            slippage = abs(actual_entry_price - p_order['target_price']) / p_order['target_price']
                            if p_order['used_market_order'] and slippage > BotConfig.MAX_MARKET_SLIPPAGE_PCT:
                                log_message(f"🚨 {symbol} FATAL Slippage {slippage*100:.2f}% > {BotConfig.MAX_MARKET_SLIPPAGE_PCT*100:.2f}%. Closing to protect Stop Distance.")
                                create_order_safe(ex, symbol, 'market', 'sell' if side == 'LONG' else 'buy', final_qty, None, {'reduceOnly': True})
                                continue

                            hard_stop_price = actual_entry_price - p_order['stop_distance'] if side == 'LONG' else actual_entry_price + p_order['stop_distance']
                            
                            mmr = 0.004 if p_order['target_sector'] == 'MAJOR' else 0.008
                            lev = p_order['lev']
                            est_liq_price = actual_entry_price * (1 - (1/lev) + mmr) if side == 'LONG' else actual_entry_price * (1 + (1/lev) - mmr)
                            if (side == 'LONG' and hard_stop_price <= est_liq_price * 1.015) or (side == 'SHORT' and hard_stop_price >= est_liq_price * 0.985):
                                log_message(f"Liquidation Block (Post-Fill): {symbol}. Closing.")
                                create_order_safe(ex, symbol, 'market', 'sell' if side == 'LONG' else 'buy', final_qty, None, {'reduceOnly': True})
                                continue
                                
                            applied_fee_rate = BotConfig.TAKER_FEE_RATE if p_order['used_market_order'] else BotConfig.MAKER_FEE_RATE
                            entry_fee_total = actual_entry_price * final_qty * applied_fee_rate
                            
                            entry_data = {
                                "symbol": symbol, "amount": final_qty, "avg_price": actual_entry_price, "leverage": lev, 
                                "side": side, "score": p_order['score'], "time": tw_now.strftime("%Y-%m-%d %H:%M:%S"), 
                                "partial_closed": False, "entry_atr": p_order['hybrid_atr'], "current_atr": p_order['hybrid_atr'], 
                                "realized_pnl": 0.0, "prepaid_entry_fee": entry_fee_total, "used_entry_fee": 0.0, 
                                "accumulated_reconciled_fee": 0.0, "trailing_stop": hard_stop_price, 
                                "initial_hard_stop": hard_stop_price, "entry_mode": p_order['entry_mode'], "breakeven_set": False, 
                                "highest_price": actual_entry_price, "lowest_price": actual_entry_price,
                                "entry_adx_4h": round(p_order['c_adx'], 2), "entry_vol_ratio_30m": round(p_order['vol_ratio'], 2), "entry_rs": round(p_order['rs_value'], 4),
                                "used_market_order": p_order.get('used_market_order', False) # 💡 V32.4: Telemetry 存檔
                            }
                            
                            ledger["holdings" if side == "LONG" else "shorts"][coin] = entry_data
                            ledger["daily_trades_count"] = ledger.get("daily_trades_count", 0) + 1
                            
                            rsi_threshold_str = f"> {p_order['rsi_short_threshold']}" if side == "SHORT" else f"< {p_order['rsi_long_threshold']}"
                            vwap_str = f" > VWAP" if p_order['price_above_vwap'] else (f" < VWAP" if p_order['price_below_vwap'] else "")
                            if p_order['vwap_rising'] and side == "LONG": vwap_str += "(↗️推升)"
                            elif p_order['vwap_falling'] and side == "SHORT": vwap_str += "(↘️砸盤)"

                            rs_str = f"{p_order['rs_value']*100:+.2f}%"
                            trades_executed.append(f"💰 [建倉] {coin} ({side})\n   - 均價：{actual_entry_price:.4f}{vwap_str}\n   - 槓桿：{lev}x\n   - 分數：{p_order['score']}\n   - RS矩陣：{rs_str}\n   - RSI門檻：{rsi_threshold_str}\n   - 理由：{', '.join(p_order['reasons'])}")
                            
                        except Exception as e: log_message(f"Error processing pending order for {symbol}: {e}")

                save_ledger(ledger)
                
                applied_risk_str = f"{max_applied_risk_pct*100:.2f}%" if max_applied_risk_pct is not None else "未觸發"
                
                report_header = f"🚀 【Lesley 引擎 v{BotConfig.VERSION}】\n\n"
                
                if ledger.get('pause_until_long'):
                    report_header += f"⏸️ **LONG 方向冷卻中** (至 {ledger['pause_until_long']})\n"
                if ledger.get('pause_until_short'):
                    report_header += f"⏸️ **SHORT 方向冷卻中** (至 {ledger['pause_until_short']})\n"
                if ledger.get('pause_until_long') or ledger.get('pause_until_short'):
                    report_header += "\n"

                if btc_filter_msg:
                    report_header += f"{btc_filter_msg}\n"

                report = report_header
                report += f"📈 **BTC 狀態**：ADX = **{btc_adx_str}** ({btc_trend})\n"
                report += f"🛡️ **動態風險率**：{adjusted_risk_pct*100:.2f}% / {applied_risk_str}\n"
                report += f"⚠️ **組合 CVaR 風險**：{(current_portfolio_risk / total_equity)*100:.2f}%\n"
                report += f"📉 **組合相關性**：{avg_portfolio_corr:.2f}\n"
                report += f"🛑 **今日淨損益**：{ledger.get('daily_realized_pnl', 0.0):.2f} U\n\n"
                
                if exits_executed: report += "🛡️ **平倉淨結算**：\n" + "\n".join(exits_executed) + "\n\n"
                if trades_executed: report += "💰 **建倉通知**：\n" + "\n".join(trades_executed) + "\n\n"
                
                if near_misses:
                    report += "👀 **高分遺珠觀測 (Score ≥ 52)**：\n" + "\n".join(near_misses) + "\n\n"
                    
                report += f"📊 **即時總權益**：{ledger.get('total_value_usdt', 0.0):.2f} USDT"
                
                last_report_hour_file = os.path.join(BotConfig.WORKSPACE_DIR, "memory/last_trader_hour.txt")
                current_hour = tw_now.hour
                try:
                    with open(last_report_hour_file, 'r') as f:
                        last_reported_hour = int(f.read().strip())
                except:
                    last_reported_hour = -1

                hourly_report_trigger = (current_hour != last_reported_hour)
                if hourly_report_trigger:
                    with open(last_report_hour_file, 'w') as f:
                        f.write(str(current_hour))

                if exits_executed or trades_executed or btc_filter_msg or hourly_report_trigger or near_misses:
                    send_tg_msg(report)
                
                if pending_daily_report_data:
                    send_daily_summary_report(ledger, pending_daily_report_data[0], pending_daily_report_data[1], pending_daily_report_data[2])
                
            except Exception as e: 
                log_message(f"Global Error: {e}")
                send_tg_msg(f"🚨 系統發生致命錯誤，掃描中斷：\n{e}")

    except BlockingIOError:
        pass 
    except Exception as e:
        log_message(f"🚨 執行環境致命錯誤: {e}")

if __name__ == "__main__":
    run_trading()
