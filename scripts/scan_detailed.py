import ccxt
import pandas as pd
import pandas_ta as ta
import json

def get_detailed_opportunities():
    exchange = ccxt.binance({'options': {'defaultType': 'future'}})
    tickers = exchange.fetch_tickers()
    futures_pairs = [s for s in tickers if s.endswith('/USDT:USDT')]
    # 增加數量
    sorted_pairs = sorted(futures_pairs, key=lambda x: float(tickers[x].get('quoteVolume', 0)), reverse=True)
    top_symbols = sorted_pairs[:50]

    results = []
    for symbol in top_symbols:
        try:
            ohlcv = exchange.fetch_ohlcv(symbol, timeframe='1h', limit=100)
            df = pd.DataFrame(ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
            df['RSI'] = ta.rsi(df['close'], length=14)
            macd = ta.macd(df['close'])
            if macd is None: continue
            df = pd.concat([df, macd], axis=1)
            
            latest = df.iloc[-1]
            prev = df.iloc[-2]
            
            # 過濾掉數據異常的幣種 (RSI=0 或接近 100)
            if latest['RSI'] <= 5 or latest['RSI'] >= 95: continue
            
            price = latest['close']
            rsi = latest['RSI']
            m, s = latest['MACD_12_26_9'], latest['MACDs_12_26_9']
            pm, ps = prev['MACD_12_26_9'], prev['MACDs_12_26_9']
            
            macd_gap = m - s
            prev_macd_gap = pm - ps
            
            buy_score = 0
            # 判斷接近金叉
            if pm < ps and m < s and macd_gap > prev_macd_gap:
                buy_score += 30 # 差值縮小中
            if pm < ps and m > s:
                buy_score += 60 # 剛金叉
            
            # RSI 偏低加分
            if rsi < 45:
                buy_score += (50 - rsi)
                
            results.append({
                'symbol': symbol.split(':')[0],
                'price': price,
                'rsi': rsi,
                'macd_trend': '縮小' if macd_gap > prev_macd_gap else '擴大',
                'buy_score': buy_score
            })
        except:
            continue
    
    top_buys = sorted(results, key=lambda x: x['buy_score'], reverse=True)[:5]
    print(json.dumps(top_buys, indent=2, ensure_ascii=False))

if __name__ == "__main__":
    get_detailed_opportunities()
