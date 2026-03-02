import ccxt
import pandas as pd
import pandas_ta as ta
import json

def get_top_opportunities():
    exchange = ccxt.binance({'options': {'defaultType': 'future'}})
    tickers = exchange.fetch_tickers()
    # Find active USDT perpetual futures
    futures_pairs = [s for s in tickers if 'USDT' in s]
    sorted_pairs = sorted(futures_pairs, key=lambda x: float(tickers[x].get('quoteVolume', 0)), reverse=True)
    top_symbols = sorted_pairs[:20]

    results = []
    for symbol in top_symbols:
        try:
            # Handle ccxt symbol format
            ohlcv = exchange.fetch_ohlcv(symbol, timeframe='1h', limit=50)
            df = pd.DataFrame(ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
            df['RSI'] = ta.rsi(df['close'], length=14)
            macd = ta.macd(df['close'])
            if macd is None: continue
            df = pd.concat([df, macd], axis=1)
            
            latest = df.iloc[-1]
            prev = df.iloc[-2]
            
            price = latest['close']
            rsi = latest['RSI']
            m, s = latest['MACD_12_26_9'], latest['MACDs_12_26_9']
            pm, ps = prev['MACD_12_26_9'], prev['MACDs_12_26_9']
            
            macd_diff = m - s
            prev_macd_diff = pm - ps
            
            buy_score = 0
            if rsi < 40: buy_score += (45 - rsi)
            if macd_diff > prev_macd_diff: buy_score += 10
            if prev_macd_diff < 0 and macd_diff > 0: buy_score += 50
            
            sell_score = 0
            if rsi > 60: sell_score += (rsi - 55)
            if macd_diff < prev_macd_diff: sell_score += 10
            if prev_macd_diff > 0 and macd_diff < 0: sell_score += 50
            
            results.append({
                'symbol': symbol,
                'price': price,
                'rsi': rsi,
                'buy_score': buy_score,
                'sell_score': sell_score
            })
        except:
            continue
    
    if not results:
        print(json.dumps({"error": "No data found"}))
        return

    best_buy = sorted(results, key=lambda x: x['buy_score'], reverse=True)[0]
    best_sell = sorted(results, key=lambda x: x['sell_score'], reverse=True)[0]
    
    print(json.dumps({'best_buy': best_buy, 'best_sell': best_sell}, indent=2))

if __name__ == "__main__":
    get_top_opportunities()
