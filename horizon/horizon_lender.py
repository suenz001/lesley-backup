import asyncio
import websockets
import json
import hashlib
import hmac
import time
import signal
import sys
import logging
import math
import statistics
import os
from datetime import datetime
from collections import deque

# ==========================================
# 參數設定 (地平線 Horizon - V36.2 記憶優化版 - Lesley 部署版)
# ==========================================
BITFINEX_CREDS_PATH = "/home/ubuntu/.openclaw/workspace/credentials/bitfinex_api.json"
STATE_FILE = "/home/ubuntu/.openclaw/workspace/horizon/horizon_state.json" 

try:
    with open(BITFINEX_CREDS_PATH, 'r') as f:
        creds = json.load(f)
    API_KEY = creds.get("access_key")
    API_SECRET = creds.get("secret_key")
except Exception as e:
    print(f"❌ 啟動失敗：找不到 API 金鑰檔案，請確認 {BITFINEX_CREDS_PATH}。")
    sys.exit(1)

TELEGRAM_CHAT_ID = "-5152334584"

if not API_KEY or not API_SECRET:
    raise ValueError("❌ 啟動失敗：API 金鑰無效。")

SYMBOL = 'fUSD'
MIN_LEND_AMOUNT = 150.0  
PERIOD = 2  
MIN_RATE_FLOOR = 0.000096   
RESERVE_AMOUNT = 5.0
MAX_TOTAL_EXPOSURE = 20000.0
MAX_SINGLE_LEND = 5000.0

# 量化策略參數
LAMBDA_VOL = 0.000001
LAMBDA_GAP = 0.000002
MIN_EXP_DEPTH = 100.0
QUOTE_INTERVAL = 5
EMA_PERIODS = 20

# 終極風控參數
MAX_DRAWDOWN_PERCENT = 5.0
MAX_DAILY_LOSS = 50.0
MAX_CONSECUTIVE_UNFILLED = 20
COOLDOWN_SECONDS = 300

# Regime 配置
REGIME_CONFIG = {
    "STABLE": {"exposure": 0.95, "min_utility": 0.00002, "haircut": 1.0, "loop_ms": 1000, "requote_sec": 60},
    "EXPANSION": {"exposure": 0.90, "min_utility": 0.00005, "haircut": 1.0, "loop_ms": 500, "requote_sec": 30},
    "LIQUIDATION": {"exposure": 0.85, "min_utility": 0.00010, "haircut": 0.7, "loop_ms": 200, "requote_sec": 15}
}

# API 欄位安全映射字典
SCHEMA = {
    "OFFER": {"id": 0, "symbol": 1, "amount": 4, "status": 8, "rate": 14},
    "CREDIT": {"id": 0, "symbol": 1, "amount": 5, "status": 7, "rate": 11, "mts_opening": 13}
}

LOG_FILE = "/home/ubuntu/.openclaw/workspace/horizon/horizon_active.log"
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[logging.FileHandler(LOG_FILE, encoding='utf-8'), logging.StreamHandler(sys.stdout)]
)

class HorizonEngineV36:
    def __init__(self):
        self.ws_url = "wss://api.bitfinex.com/ws/2"
        self.is_running = True
        self._kill_pending = False
        self.book_initialized = False
        self.ws = None

        self.last_book_update = time.time()
        self.last_quote_time = 0
        self.last_successful_fill = time.time()
        self.last_api_sync_time = 0   
        self.last_force_sync = 0      
        self.last_save_time = 0  # ✅ 新增：記憶存檔的節流計時器
        self.cooldown_until = 0
        self.in_cooldown = False
        self.book_channel_id = None

        self.wallets, self.active_offers, self.active_credits, self.lender_offers = {}, {}, {}, {}
        self.borrower_offers = {} 
        self.intentional_cancels = set()

        self.rates_window = deque(maxlen=20)
        self.vol_history = deque(maxlen=50)
        self.gap_history = deque(maxlen=30)
        self.current_regime = "STABLE"

        # PnL 指標
        self.peak_equity = 0.0
        self.total_interest_earned = 0.0
        self.daily_pnl = 0.0
        self.current_date = datetime.utcnow().date()
        self.consecutive_unfilled = 0
        self.metrics = {r: {"offers": 0, "fills": 0} for r in REGIME_CONFIG.keys()}

        self.decision_lock = asyncio.Lock()
        self.is_transitioning = False

        # 讀取歷史 EMA 記憶
        self.ema_rate = self.load_state()

        import ccxt
        self.ex = ccxt.bitfinex({
            'apiKey': API_KEY,
            'secret': API_SECRET,
            'version': 'v2',
            'enableRateLimit': True,
        })
        self.ex.headers = {}

    def load_state(self):
        try:
            if os.path.exists(STATE_FILE):
                with open(STATE_FILE, 'r') as f:
                    state = json.load(f)
                    last_time = state.get('timestamp', 0)
                    if time.time() - last_time < 7200:
                        ema_val = state.get('ema_rate')
                        # ✅ 防呆修復：確保 ema_val 不是 None 才會進行格式化，防止 TypeError 被隱藏
                        if ema_val is not None:
                            logging.info(f"💾 成功載入歷史 EMA 記憶: {ema_val:.8f}")
                            return ema_val
                    else:
                        logging.info("♻️ 歷史記憶已過期 (>2小時)，重新計算 EMA。")
        except Exception as e:
            logging.warning(f"⚠️ 讀取記憶檔失敗: {e}")
        return None

    def save_state(self):
        try:
            with open(STATE_FILE, 'w') as f:
                json.dump({
                    'ema_rate': self.ema_rate,
                    'timestamp': time.time()
                }, f)
        except Exception as e:
            pass  

    async def send_tg(self, text):
        cmd = ["/usr/bin/openclaw", "message", "send", "--channel", "telegram", "--target", TELEGRAM_CHAT_ID, "--message", f"🌅 地平線:\n{text}"]
        for attempt in range(3):
            try:
                process = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL
                )
                await asyncio.wait_for(process.communicate(), timeout=15)
                break
            except Exception as e:
                if attempt == 2:
                    logging.error(f"TG 推播失敗 (已重試3次): {e}")
                else:
                    await asyncio.sleep(2)

    def stop(self):
        logging.info("🛑 執行安全停機...")
        self.is_running = False

    def reset_state_for_reconnect(self):
        self.book_initialized = False
        self.wallets.clear()
        self.active_offers.clear()
        self.active_credits.clear() 
        self.lender_offers.clear()
        self.borrower_offers.clear() 
        self.intentional_cancels.clear()

    def generate_auth_payload(self):
        nonce = str(int(time.time() * 1000000))
        sig = hmac.new(API_SECRET.encode('utf8'), f'AUTH{nonce}'.encode('utf8'), digestmod=hashlib.sha384).hexdigest()
        return {'event': 'auth', 'apiKey': API_KEY, 'authSig': sig, 'authPayload': f'AUTH{nonce}', 'authNonce': nonce, 'filter': ['funding', 'wallet']}

    def fetch_initial_wallets(self):
        try:
            wallets = self.ex.private_post_auth_r_wallets()
            for w in wallets:
                if w[0] == 'funding' and float(w[4]) > 0:
                    self.wallets[w[1]] = float(w[4])
                    logging.info(f"💰 Initial wallet: {w[1]} = {w[4]}")
        except Exception as e:
            logging.error(f"⚠️ Failed to fetch initial wallets: {e}")

    def parse_funding_item(self, item, is_offer=True):
        if not item: return None
        try:
            s = SCHEMA["OFFER"] if is_offer else SCHEMA["CREDIT"]
            if len(item) <= max(s.values()): return None 

            res = {
                "id": item[s["id"]],
                "symbol": item[s["symbol"]],
                "amount": float(item[s["amount"]]),
                "status": str(item[s["status"]]),
                "rate": float(item[s["rate"]])
            }
            if not is_offer and "mts_opening" in s:
                res["mts_opening"] = item[s["mts_opening"]]
            return res
        except Exception as e:
            logging.error(f"⚠️ 解析錯誤 {e}, Raw: {item}")
            return None

    def calculate_actual_earned(self, credit):
        mts_open = credit.get("mts_opening")
        if mts_open:
            duration_ms = max(time.time() * 1000.0 - mts_open, 3600000.0)
            duration_days = duration_ms / 86400000.0
        else:
            duration_days = PERIOD 

        return (credit["rate"] * credit["amount"] * duration_days) * 0.85

    async def connect(self):
        await self.send_tg("✅ 系統啟動，地平線 V36.2 記憶效能最佳化版上線。")
        while self.is_running and not self._kill_pending:
            try:
                logging.info("🔗 連線至 Bitfinex...")
                logging.info("⏳ Waiting for WebSocket connection...")
                ws = await asyncio.wait_for(websockets.connect(self.ws_url, ping_interval=20, ping_timeout=20), timeout=30)
                logging.info("✅ WebSocket connected!")
                try:
                    self.ws = ws
                    self.reset_state_for_reconnect()
                    await ws.send(json.dumps({"event": "subscribe", "channel": "book", "symbol": SYMBOL, "prec": "P0", "len": "25"}))
                    await ws.send(json.dumps(self.generate_auth_payload()))
                    self.fetch_initial_wallets()
                    await self.listen(ws)
                finally:
                    await ws.close()
                    logging.info("🔌 WebSocket closed")
            except Exception as e:
                if self.is_running and not self._kill_pending:
                    logging.error(f"❌ WS 異常: {e}")
                    await asyncio.sleep(5)

    async def listen(self, ws):
        logging.info("🎧 Entering listen loop...")
        async for message in ws:
            if not self.is_running or self._kill_pending: break
            data = json.loads(message)
            self.last_book_update = time.time()
            if isinstance(data, list) and len(data) > 1:
                chan_id, payload = data[0], data[1]
                if payload == 'hb': continue
                if payload == 'n' and len(data) > 2:
                    logging.info(f"🔔 NOTIFICATION: {data[2]}")
                if chan_id == self.book_channel_id: self.process_book_update(payload)
                elif chan_id == 0: await self.handle_private_event(data[1], data[2] if len(data) > 2 else [])
            elif isinstance(data, dict) and data.get('event') == 'subscribed':
                self.book_channel_id = data.get('chanId')

    def process_book_update(self, payload):
        if not payload: return
        try:
            orders = payload if isinstance(payload[0], list) else [payload]
            for order in orders:
                if len(order) < 4: continue
                rate, period, count, amount = order[:4]
                period = int(period)
                if amount < 0:
                    if count == 0: self.lender_offers.pop(rate, None)
                    else: self.lender_offers[rate] = abs(amount)
                else:
                    if period not in self.borrower_offers:
                        self.borrower_offers[period] = {}
                    if count == 0:
                        self.borrower_offers[period].pop(rate, None)
                    else:
                        self.borrower_offers[period][rate] = amount
                        
                borrower_count = sum(len(v) for v in self.borrower_offers.values())
                logging.debug(f"📖 Book: rate={rate:.8f} period={period} amount={amount} | lender={len(self.lender_offers)} borrower={borrower_count}")
        except Exception as e:
            logging.error(f"⚠️ Book 結構解析異常: {e}")
            return

        if not self.book_initialized and self.lender_offers:
            self.book_initialized = True
            logging.info("📚 Book 同步完成 (Lender Offers 已載入)。")

    async def handle_private_event(self, event_type, event_data):
        if not event_data: return

        if isinstance(event_data, list) and event_data and isinstance(event_data[0], list):
            items = event_data
        else:
            items = [event_data] if event_data else []

        if event_type in ['ws', 'wu', 'fls']:
            if (time.time() - self.last_force_sync) < 5:
                return
            logging.info(f"🔍 Processing wallet event: {event_type}, items: {items[:3] if items else 'empty'}")
            for w in items:
                if isinstance(w, list) and len(w) > 1 and w[0] == 'funding':
                    self.wallets[w[1]] = float(w[4]) if len(w) > 4 and w[4] else 0.0
                    logging.info(f"💰 Wallet update: {w[1]} = {self.wallets.get(w[1], 0)}")

        elif event_type in ['os', 'ou', 'oc', 'fos', 'fou', 'foc', 'fon']:
            for o in items:
                parsed = self.parse_funding_item(o, is_offer=True)
                if not parsed or parsed["symbol"] != SYMBOL: continue
                oid, status = parsed["id"], parsed["status"]

                if 'ACTIVE' in status or 'PARTIALLY FILLED' in status:
                    if oid not in self.active_offers:
                        rate = parsed['rate']
                        display_rate = rate * 100 if rate > 0.5 else rate * 36500
                        msg = f"✅ 掛單成功！\n金額: {parsed['amount']} USD | 利率: {display_rate:.2f}% | 期限: {PERIOD} 天"
                        asyncio.create_task(self.send_tg(msg))
                    self.active_offers[oid] = {"rate": parsed["rate"], "amount": parsed["amount"]}
                else:
                    if oid in self.active_offers:
                        if 'CANCELED' in status and 'PARTIALLY FILLED' not in status:
                            if oid not in self.intentional_cancels:
                                self.consecutive_unfilled += 1
                    self.active_offers.pop(oid, None)
                    self.intentional_cancels.discard(oid)

        elif event_type in ['cs', 'fcs']:
            snapshot_ids = set()
            for c in items:
                parsed = self.parse_funding_item(c, is_offer=False)
                if not parsed or parsed["symbol"] != SYMBOL: continue
                if 'ACTIVE' in parsed["status"]:
                    snapshot_ids.add(parsed["id"])
                    if parsed["id"] not in self.active_credits:
                        self.consecutive_unfilled = 0
                        self.last_successful_fill = time.time()
                        self.metrics[self.current_regime]["fills"] += 1
                    self.active_credits[parsed["id"]] = {"rate": parsed["rate"], "amount": parsed["amount"], "mts_opening": parsed.get("mts_opening")}

            for cid in list(self.active_credits.keys()):
                if cid not in snapshot_ids:
                    credit = self.active_credits.pop(cid)
                    earned_net = self.calculate_actual_earned(credit)
                    logging.info("🔄 偵測到離線期間還款，執行 PnL 追補結算。")
                    self.update_pnl(earned_net)

        elif event_type in ['cu', 'cc', 'fcn', 'fcu', 'fcc']:
            for c in items:
                parsed = self.parse_funding_item(c, is_offer=False)
                if not parsed or parsed["symbol"] != SYMBOL: continue
                cid, status = parsed["id"], parsed["status"]

                if 'ACTIVE' in status:
                    if cid not in self.active_credits:
                        self.consecutive_unfilled = 0
                        self.last_successful_fill = time.time()
                        self.metrics[self.current_regime]["fills"] += 1
                        rate = parsed['rate']
                        display_rate = rate * 100 if rate > 0.5 else rate * 36500
                        msg = f"⚡ 資金秒借出 (已配對)！\n金額: {parsed['amount']} USD | 利率: {display_rate:.2f}% | 期限: {PERIOD} 天"
                        asyncio.create_task(self.send_tg(msg))
                    self.active_credits[cid] = {"rate": parsed["rate"], "amount": parsed["amount"], "mts_opening": parsed.get("mts_opening")}
                else:
                    if cid in self.active_credits:
                        credit = self.active_credits.pop(cid)
                        earned_net = self.calculate_actual_earned(credit)
                        self.update_pnl(earned_net)

    def update_pnl(self, earned_net):
        today = datetime.utcnow().date()
        if today != self.current_date:
            self.daily_pnl = 0.0
            self.current_date = today

        if earned_net > 100.0:
            logging.error(f"⚠️ PnL 異常大值偵測: {earned_net:.2f} USD，僅記錄不強制歸零，請人工核對。")

        self.total_interest_earned += earned_net
        self.daily_pnl += earned_net

        msg = f"🤝 對方已還款！\n💰 淨利入帳: {earned_net:.4f} USD\n📈 累計淨利: {self.total_interest_earned:.4f} USD\n📅 今日 PnL: {self.daily_pnl:.4f} USD"
        logging.info(msg.replace('\n', ' | '))
        if earned_net > 0: asyncio.create_task(self.send_tg(msg))

        if self.daily_pnl < -MAX_DAILY_LOSS and not self._kill_pending:
            self._kill_pending = True
            asyncio.create_task(self.execute_kill_switch(f"單日虧損達硬上限 {-self.daily_pnl:.2f} USD"))

    async def cancel_offer_safely(self, oid):
        self.intentional_cancels.add(oid)
        try:
            if self.ws:
                await self.ws.send(json.dumps([0, "foc", None, {"id": oid}]))
                logging.info(f"⏳ 撤單指令已送出 (OID: {oid})，等待交易所確認...")
        except Exception as e:
            logging.error(f"⚠️ 撤單指令發送失敗 (OID: {oid}): {e}")

    async def execute_kill_switch(self, reason):
        if not self.is_running: return
        self._kill_pending = True
        self.is_running = False
        logging.critical(f"🚨 觸發硬性熔斷: {reason}")
        await self.send_tg(f"🚨 系統熔斷!\n原因: {reason}\n已停止新報價。")
        if self.ws:
            to_cancel = list(self.active_offers.keys())
            for oid in to_cancel: await self.cancel_offer_safely(oid)

    async def strategy_control_loop(self):
        while self.is_running and not self._kill_pending:
            config = REGIME_CONFIG[self.current_regime]
            await asyncio.sleep(config["loop_ms"] / 1000)
            if not self.book_initialized or self.is_transitioning or self._kill_pending: continue

            if time.time() < self.cooldown_until:
                if not self.in_cooldown:
                    self.in_cooldown = True
                    await self.send_tg(f"❄️ 觸發保護機制，進入冷卻期。")
                continue
            elif self.in_cooldown:
                self.in_cooldown = False
                self.consecutive_unfilled = 0
                self.last_successful_fill = time.time()
                await self.send_tg("☀️ 冷卻結束，地平線繼續衝！")

            if self.consecutive_unfilled >= MAX_CONSECUTIVE_UNFILLED:
                self.cooldown_until = time.time() + COOLDOWN_SECONDS
                continue

            if time.time() - self.last_successful_fill > 14400:
                self.cooldown_until = time.time() + (COOLDOWN_SECONDS * 2)
                self.last_successful_fill = time.time()
                msg = f"🛡️ 超過 4 小時無成交，啟動深度冷卻保護。"
                logging.warning(msg)
                await self.send_tg(msg)
                continue

            sync_data = await self.fetch_sync_data()
            
            async with self.decision_lock:
                if sync_data:
                    new_wallets, new_offers, new_credits = sync_data
                    self.wallets.update(new_wallets)
                    self.active_offers.clear()
                    self.active_offers.update(new_offers)
                    self.active_credits.clear()
                    self.active_credits.update(new_credits)
                    logging.info(f"🔄 Force sync: wallet={self.wallets.get('USD', 0)}, offers={len(self.active_offers)}, credits={len(self.active_credits)}")
                
                await self.run_logic()

    async def fetch_sync_data(self):
        if time.time() - self.last_api_sync_time < 10:
            return None

        try:
            wallets_data = await asyncio.to_thread(self.ex.private_post_auth_r_wallets)
            offers_data = await asyncio.to_thread(self.ex.private_post_auth_r_funding_offers, {'symbol': SYMBOL})
            credits_data = await asyncio.to_thread(self.ex.private_post_auth_r_funding_credits, {'symbol': SYMBOL})

            new_wallets = {}
            for w in wallets_data:
                if w[0] == 'funding' and w[1] == 'USD':
                    new_wallets['USD'] = float(w[4])

            new_offers = {}
            for o in offers_data:
                if len(o) > 14 and 'ACTIVE' in str(o[8]):
                    new_offers[o[0]] = {'rate': o[14], 'amount': o[4]}

            new_credits = {}
            for c in credits_data:
                if len(c) > 13 and 'ACTIVE' in str(c[7]):
                    new_credits[c[0]] = {'amount': c[5], 'rate': c[11], 'mts_opening': c[13]}

            self.last_api_sync_time = time.time()
            self.last_force_sync = time.time()

            return (new_wallets, new_offers, new_credits)
        except Exception as e:
            logging.warning(f"⚠️ Force sync failed: {e}")
            self.last_api_sync_time = time.time() - 8
            return None

    async def run_logic(self):
        if self._kill_pending or (len(self.lender_offers) == 0 and len(self.borrower_offers.get(PERIOD, {})) == 0): return

        sorted_offers = sorted(self.lender_offers.keys())
        current_best_offer = sorted_offers[0] if sorted_offers else 0.0
        if current_best_offer > 0:
            self.rates_window.append(current_best_offer)

        if len(self.rates_window) >= 2 and self.rates_window[-2] > 0:
            self.vol_history.append(abs(math.log(current_best_offer / self.rates_window[-2])))
            if len(sorted_offers) >= 3:
                self.gap_history.append(sorted_offers[2] - sorted_offers[0])

        if len(self.vol_history) < 2 or len(self.gap_history) < 2:
            return

        # ======== 統計與 Regime 計算 ========
        try:
            v_std = max(statistics.stdev(self.vol_history), 1e-12)
            vol_z = (self.vol_history[-1] - statistics.mean(self.vol_history)) / v_std
            g_std = max(statistics.stdev(self.gap_history), 1e-12)
            gap_z = (self.gap_history[-1] - statistics.mean(self.gap_history)) / g_std
        except Exception as e:
            logging.error(f"⚠️ 統計計算錯誤: {e}")
            return

        alpha = 2 / (EMA_PERIODS + 1)
        self.ema_rate = current_best_offer if self.ema_rate is None else (current_best_offer * alpha) + (self.ema_rate * (1 - alpha))
        
        # ✅ 保護磁碟效能：每 60 秒才寫入一次存檔
        if time.time() - self.last_save_time > 60:
            self.save_state()
            self.last_save_time = time.time()

        new_regime = "STABLE"
        if vol_z > 1.5:
            new_regime = "LIQUIDATION" if (current_best_offer - self.ema_rate) < 0 else "EXPANSION"

        if new_regime != self.current_regime:
            self.current_regime = new_regime
            self.is_transitioning = True
            self.consecutive_unfilled = 0
            self.last_quote_time = 0
            to_cancel = list(self.active_offers.keys())
            for oid in to_cancel: await self.cancel_offer_safely(oid)
            await asyncio.sleep(1)
            self.is_transitioning = False
            logging.info("🔄 Regime切換，暫停報價")
            return

        # ======== 資金與風控計算 ========
        available = self.wallets.get(SYMBOL.replace('f', ''), 0.0)
        active_loans = sum(c["amount"] for c in self.active_credits.values())
        equity = available + active_loans

        if equity <= 0: return

        if self.peak_equity == 0: self.peak_equity = equity
        self.peak_equity = max(self.peak_equity, equity)

        params = REGIME_CONFIG[self.current_regime]
        dynamic_exposure = params["exposure"]
        haircut = params.get("haircut", 1.0)

        utility = current_best_offer - (LAMBDA_VOL * vol_z**2) - (LAMBDA_GAP * gap_z**2)
        if utility < params["min_utility"]: return
        if time.time() - self.last_quote_time < QUOTE_INTERVAL: return

        if len(sorted_offers) >= 3:
            d1, d2, d3 = self.lender_offers[sorted_offers[0]], self.lender_offers[sorted_offers[1]], self.lender_offers[sorted_offers[2]]
            exp_depth = d1 + (0.6 * d2) + (0.36 * d3)
            if exp_depth < MIN_EXP_DEPTH: return

        # ======== 執行下單邏輯 ========
        target_amount = min((equity * dynamic_exposure * haircut), MAX_TOTAL_EXPOSURE) - active_loans
        lend_amount = max(0.0, target_amount - RESERVE_AMOUNT)
        lend_amount = min(lend_amount, MAX_SINGLE_LEND, available)

        current_available = self.wallets.get(SYMBOL.replace('f', ''), 0.0)

        if lend_amount < MIN_LEND_AMOUNT:
            return

        if self.active_offers:
            existing_rate = list(self.active_offers.values())[0]["rate"]
            two_day_bids = self.borrower_offers.get(PERIOD, {})
            
            market_best = 0.0
            if two_day_bids:
                market_best = max(two_day_bids.keys())
            elif self.lender_offers:
                sorted_rates = sorted(self.lender_offers.keys())
                cumulative_amount = 0.0
                market_best = sorted_rates[0]
                for rate in sorted_rates:
                    cumulative_amount += self.lender_offers[rate]
                    market_best = rate
                    if cumulative_amount >= 1200.0:
                        break

            if market_best > 0 and existing_rate > market_best * 1.005:
                logging.info(f"🔄 利率落後市場，撤單重掛！市場綜合最優:{market_best:.8f} 我們:{existing_rate:.8f}")
                for oid in list(self.active_offers.keys()):
                    await self.cancel_offer_safely(oid)
                await asyncio.sleep(1)
                return
            else:
                return

        if lend_amount > current_available:
            logging.warning(f"⚠️ 餘額不足，放棄下單。計算: {lend_amount:.2f}, 實際: {current_available:.2f}")
            return

        target_rate = 0.0
        absolute_floor = MIN_RATE_FLOOR
        dynamic_floor = (self.ema_rate * 0.98) if self.ema_rate and self.ema_rate > 0 else absolute_floor
        
        two_day_bids = self.borrower_offers.get(PERIOD, {})
        if two_day_bids:
            best_2day_bid = max(two_day_bids.keys())
            target_rate = max(best_2day_bid, dynamic_floor, absolute_floor)
            logging.info(f"📊 定價決策(Borrower優先) | 2天期最高Bid:{best_2day_bid:.8f} | 最終報價:{target_rate:.8f} (年化{target_rate*36500:.2f}%)")
        elif self.lender_offers:
            sorted_rates = sorted(self.lender_offers.keys())
            cumulative_amount = 0.0
            target_market_rate = sorted_rates[0]
            for rate in sorted_rates:
                cumulative_amount += self.lender_offers[rate]
                target_market_rate = rate
                if cumulative_amount >= 1200.0:
                    break
            base_target = target_market_rate * 0.99985
            target_rate = max(base_target, dynamic_floor, absolute_floor)
            logging.info(f"📊 定價決策(Lender備用) | 有效前緣:{target_market_rate:.8f} | 累積深度:{cumulative_amount:.0f}USD | 最終報價:{target_rate:.8f} (年化{target_rate*36500:.2f}%)")
        else:
            return

        target_rate_str = f"{target_rate:.8f}"
        self.last_quote_time = time.time()
        self.metrics[self.current_regime]["offers"] += 1

        logging.info(f"📤 準備送單: fon | amount={lend_amount:.2f} | rate={target_rate_str} | period={PERIOD}")

        await self.ws.send(json.dumps([
            0, "fon", None, {
                "type": "LIMIT",
                "symbol": SYMBOL,
                "amount": str(round(lend_amount, 2)),
                "rate": target_rate_str,
                "period": PERIOD,
                "flags": 0  
            }
        ]))

    async def dynamic_requote_monitor(self):
        last_check_time = time.time()
        while self.is_running and not self._kill_pending:
            await asyncio.sleep(1)
            current_limit = REGIME_CONFIG[self.current_regime]["requote_sec"]
            if time.time() - last_check_time >= current_limit:
                last_check_time = time.time()
                if self.is_transitioning or time.time() < self.cooldown_until or self._kill_pending: continue
                async with self.decision_lock:
                    two_day_bids = self.borrower_offers.get(PERIOD, {})
                    if self.active_offers and (self.lender_offers or two_day_bids):
                        
                        effective_best = 0.0
                        if two_day_bids:
                            effective_best = max(two_day_bids.keys())
                        elif self.lender_offers:
                            sorted_rates = sorted(self.lender_offers.keys())
                            cumulative_amount = 0.0
                            effective_best = sorted_rates[0]
                            for rate in sorted_rates:
                                cumulative_amount += self.lender_offers[rate]
                                effective_best = rate
                                if cumulative_amount >= 1200.0:  
                                    break

                        if effective_best > 0:
                            to_cancel = [oid for oid, o_info in list(self.active_offers.items())
                                         if (abs(effective_best - o_info["rate"]) / effective_best) > 0.0002]
                            for oid in to_cancel: await self.cancel_offer_safely(oid)

    async def broadcast_status(self, title):
        available = self.wallets.get(SYMBOL.replace('f', ''), 0.0)
        active_loans = sum(c["amount"] for c in self.active_credits.values())
        equity = available + active_loans
        utilization = (active_loans / equity * 100) if equity > 0 else 0.0
        m = self.metrics[self.current_regime]
        fill_rate = (m["fills"] / m["offers"] * 100) if m["offers"] > 0 else 0.0
        msg = (
            f"📊 【{title}】\n"
            f"🔹 當前狀態: {self.current_regime}\n"
            f"🔹 資金總額: {equity:.2f} USD\n"
            f"🔹 資金利用率: {utilization:.1f}%\n"
            f"🔹 今日淨利: {self.daily_pnl:.4f} USD\n"
            f"🔹 累計總淨利: {self.total_interest_earned:.4f} USD\n"
            f"🔹 本狀態成交率: {fill_rate:.1f}% ({m['fills']}/{m['offers']})\n"
        )
        await self.send_tg(msg)

    async def status_reporter(self):
        while self.is_running and not self.book_initialized: await asyncio.sleep(1)
        await asyncio.sleep(5)
        await self.broadcast_status("系統啟動戰報")
        while self.is_running and not self._kill_pending:
            await asyncio.sleep(14400)
            if not self.book_initialized: continue
            await self.broadcast_status("地平線 4 小時戰報")

    async def watchdog(self):
        while self.is_running and not self._kill_pending:
            await asyncio.sleep(15)
            if self.ws and time.time() - self.last_book_update > 60:
                logging.error("💀 WS 超時假死，強制重連...")
                self.reset_state_for_reconnect()
                await self.ws.close()

bot = HorizonEngineV36()
signal.signal(signal.SIGINT, lambda s, f: bot.stop())
signal.signal(signal.SIGTERM, lambda s, f: bot.stop())

async def main():
    logging.info("🚀 啟動 地平線 (Horizon) - V36.2 記憶效能最佳化版...")
    await asyncio.gather(
        bot.connect(),
        bot.strategy_control_loop(),
        bot.dynamic_requote_monitor(),
        bot.status_reporter(),
        bot.watchdog()
    )

if __name__ == "__main__":
    try: asyncio.run(main())
    except Exception as e: logging.critical(f"系統崩潰: {e}")
