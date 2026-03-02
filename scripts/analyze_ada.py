import ccxt
import pandas as pd
import pandas_ta as ta
import json
from datetime import datetime

def analyze_ada():
    try:
        # 使用幣安獲取高品質數據
        exchange = ccxt.binance()
        # 獲取 100 根 1 小時線
        ohlcv = exchange.fetch_ohlcv('ADA/USDT', timeframe='1h', limit=100)
        
        df = pd.DataFrame(ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
        
        # 計算技術指標
        df['RSI'] = ta.rsi(df['close'], length=14)
        macd = ta.macd(df['close'])
        df = pd.concat([df, macd], axis=1)
        df['EMA_20'] = ta.ema(df['close'], length=20)
        df['EMA_50'] = ta.ema(df['close'], length=50)
        
        # 獲取最新一根線的數據
        latest = df.iloc[-1]
        prev = df.iloc[-2]
        
        analysis = {
            "symbol": "ADA/USDT",
            "price": latest['close'],
            "rsi": round(latest['RSI'], 2),
            "macd": round(latest['MACD_12_26_9'], 4),
            "macd_signal": round(latest['MACDs_12_26_9'], 4),
            "ema_20": round(latest['EMA_20'], 4),
            "ema_50": round(latest['EMA_50'], 4),
            "trend": "BULLISH" if latest['close'] > latest['EMA_20'] else "BEARISH",
            "rsi_status": "OVERBOUGHT" if latest['RSI'] > 70 else ("OVERSOLD" if latest['RSI'] < 30 else "NEUTRAL")
        }
        return analysis
    except Exception as e:
        return {"error": str(e)}

if __name__ == "__main__":
    print(json.dumps(analyze_ada(), indent=2))
