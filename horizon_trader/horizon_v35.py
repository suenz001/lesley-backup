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
import aiohttp
import os
from dotenv import load_dotenv
from datetime import datetime
from collections import deque

# ==========================================
# 參數設定 (地平線 Horizon - V35 圓滿真理版)
# ==========================================
load_dotenv()
API_KEY = os.getenv("BITFINEX_API_KEY")
API_SECRET = os.getenv("BITFINEX_API_SECRET")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "-5152334584")

if not API_KEY or not API_SECRET:
    raise ValueError("❌ 啟動失敗：找不到 API 金鑰，請確認 .env 檔案設定。")

SYMBOL = 'fUSD'
MIN_LEND_AMOUNT = 50.0
PERIOD = 2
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
    "OFFER": {"id": 0, "symbol": 1, "amount": 4, "status": 10, "rate": 14},
    "CREDIT": {"id": 0, "symbol": 1, "amount": 5, "status": 7, "rate": 11}
}

logging.basicConfig(
    level=logging.INFO, 
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[logging.FileHandler("horizon_active.log", encoding='utf-8'), logging.StreamHandler(sys.stdout)]
)

class HorizonEngineV35:
    def __init__(self):
        self.ws_url = "wss://api.bitfinex.com/ws/2"
        self.is_running = True
        self._kill_pending = False  
        self.book_initialized = False
        self.ws = None
        
        self.last_book_update = time.time()
        self.last_quote_time = 0
        self.last_successful_fill = time.time()
        self.cooldown_until = 0
        self.in_cooldown = False
        self.book_channel_id = None
        
        self.wallets, self.active_offers, self.active_credits, self.lender_offers = {}, {}, {}, {}
        self.intentional_cancels = set()
        
        self.rates_window = deque(maxlen=20)
        self.vol_history = deque(maxlen=50)
        self.gap_history = deque(maxlen=30)
        self.ema_rate = None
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
        self.tg_session = None

    async def init_tg_session(self):
        if TELEGRAM_TOKEN and TELEGRAM_CHAT_ID:
            self.tg_session = aiohttp.ClientSession()

    async def close_tg_session(self):
        if self.tg_session: await self.tg_session.close()

    async def send_tg(self, text):
        if not self.tg_session: return
        url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
        try:
            await self.tg_session.post(url, json={"chat_id": TELEGRAM_CHAT_ID, "text": f"🌅 地平線:\n{text}"})
        except Exception as e:
            logging.error(f"TG 推播失敗: {e}")

    def stop(self):
        logging.info("🛑 執行安全停機...")
        self.is_running = False

    def reset_state_for_reconnect(self):
        """
        [DO NOT CLEAR] self.active_credits
        斷線期間結束的借款，必須依賴保留的 active_credits 與重連後的快照比對，
        才能觸發 Reconciliation 進行準確的 PnL 追補計算。
        """
        self.book_initialized = False
        self.wallets.clear()
        self.active_offers.clear()
        self.lender_offers.clear()
        self.intentional_cancels.clear()

    def generate_auth_payload(self):
        nonce = str(int(time.time() * 1000000))
        sig = hmac.new(API_SECRET.encode('utf8'), f'AUTH{nonce}'.encode('utf8'), digestmod=hashlib.sha384).hexdigest()
        return {'event': 'auth', 'apiKey': API_KEY, 'authSig': sig, 'authPayload': f'AUTH{nonce}', 'authNonce': nonce, 'filter': ['funding']}

    def parse_funding_item(self, item, is_offer=True):
        if not item: return None
        try:
            s = SCHEMA["OFFER"] if is_offer else SCHEMA["CREDIT"]
            if len(item) <= max(s.values()): return None
            return {
                "id": item[s["id"]],
                "symbol": item[s["symbol"]],
                "amount": float(item[s["amount"]]),
                "rate": float(item[s["rate"]]),
                "status": item[s["status"]]
            }
        except Exception as e:
            logging.error(f"⚠️ 解析錯誤 {e}, Raw: {item}")
            return None

    async def connect(self):
        await self.init_tg_session()
        await self.send_tg("✅ 系統啟動，地平線 V35 圓滿真理版上線。")
        while self.is_running and not self._kill_pending:
            try:
                logging.info("🔗 連線至 Bitfinex...")
                async with websockets.connect(self.ws_url, ping_interval=20, ping_timeout=20) as ws:
                    self.ws = ws
                    self.reset_state_for_reconnect()
                    await ws.send(json.dumps({"event": "subscribe", "channel": "book", "symbol": SYMBOL, "prec": "P0", "len": "25"}))
                    await ws.send(json.dumps(self.generate_auth_payload()))
                    await self.listen(ws)
            except Exception as e:
                if self.is_running and not self._kill_pending:
                    logging.error(f"❌ WS 異常: {e}")
                    await asyncio.sleep(5)
        await self.close_tg_session()

    async def listen(self, ws):
        async for message in ws:
            if not self.is_running or self._kill_pending: break
            data = json.loads(message)
            self.last_book_update = time.time()
            if isinstance(data, list) and len(data) > 1:
                chan_id, payload = data[0], data[1]
                if payload == 'hb': continue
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
                if period == PERIOD:
                    if amount < 0:
                        if count == 0: self.lender_offers.pop(rate, None)
                        else: self.lender_offers[rate] = abs(amount)
        except Exception as e:
            logging.error(f"⚠️ Book 結構解析異常: {e}, Payload: {payload[:2]}...")
            return
                    
        if not self.book_initialized and self.lender_offers:
            self.book_initialized = True
            logging.info("📚 Book 同步完成 (Lender Offers 已載入)。")

    # V35 終極修補：安全 items 解析，防空 list 與 IndexError
    async def handle_private_event(self, event_type, event_data):
        if not event_data:
            return
        logging.debug(f"🔍 DEBUG {event_type} raw: {event_data[:15] if isinstance(event_data, list) else event_data}")
        
        # 安全 items 解析（防空 list、單筆、snapshot）
        if isinstance(event_data, list) and event_data and isinstance(event_data[0], list):
            items = event_data
        else:
            items = [event_data] if event_data else []
            
        if event_type in ['ws', 'wu']:
            for w in items:
                if isinstance(w, list) and len(w) > 1 and w[0] == 'funding':
                    self.wallets[w[1]] = float(w[4]) if len(w) > 4 and w[4] else 0.0
                    
        elif event_type in ['os', 'ou', 'oc']:
            for o in items:
                parsed = self.parse_funding_item(o, is_offer=True)
                if not parsed or parsed["symbol"] != SYMBOL:
                    continue
                oid, status = parsed["id"], parsed["status"]
                
                if 'ACTIVE' in status or 'PARTIALLY FILLED' in status:
                    self.active_offers[oid] = {"rate": parsed["rate"], "amount": parsed["amount"]}
                else:
                    if oid in self.active_offers:
                        if 'CANCELED' in status and 'PARTIALLY FILLED' not in status:
                            if oid in self.intentional_cancels:
                                self.intentional_cancels.discard(oid)
                            else:
                                self.consecutive_unfilled += 1
                    self.active_offers.pop(oid, None)
                    self.intentional_cancels.discard(oid)
                    
        elif event_type == 'cs':
            snapshot_ids = set()
            for c in items:
                parsed = self.parse_funding_item(c, is_offer=False)
                if not parsed or parsed["symbol"] != SYMBOL:
                    continue
                if 'ACTIVE' in parsed["status"]:
                    snapshot_ids.add(parsed["id"])
                    if parsed["id"] not in self.active_credits:
                        self.consecutive_unfilled = 0
                        self.last_successful_fill = time.time()
                        self.metrics[self.current_regime]["fills"] += 1
                    self.active_credits[parsed["id"]] = {"rate": parsed["rate"], "amount": parsed["amount"]}
                    
            # Reconciliation（離線還款追補）
            for cid in list(self.active_credits.keys()):
                if cid not in snapshot_ids:
                    credit = self.active_credits.pop(cid)
                    earned_net = (credit["rate"] * credit["amount"] * PERIOD) * 0.85
                    logging.info("🔄 偵測到離線期間還款，執行 PnL 追補結算。")
                    self.update_pnl(earned_net)
                    
        elif event_type in ['cu', 'cc']:
            for c in items:
                parsed = self.parse_funding_item(c, is_offer=False)
                if not parsed or parsed["symbol"] != SYMBOL:
                    continue
                cid, status = parsed["id"], parsed["status"]
                
                if 'ACTIVE' in status:
                    if cid not in self.active_credits:
                        self.consecutive_unfilled = 0
                        self.last_successful_fill = time.time()
                        self.metrics[self.current_regime]["fills"] += 1
                        msg = f"⚡ 資金秒借出！金額: {parsed['amount']} USD | 利率: {parsed['rate']*36500:.2f}%"
                        asyncio.create_task(self.send_tg(msg))
                    self.active_credits[cid] = {"rate": parsed["rate"], "amount": parsed["amount"]}
                else:
                    if cid in self.active_credits:
                        credit = self.active_credits.pop(cid)
                        earned_net = (credit["rate"] * credit["amount"] * PERIOD) * 0.85
                        self.update_pnl(earned_net)

    def update_pnl(self, earned_net):
        today = datetime.utcnow().date()
        if today != self.current_date:
            self.daily_pnl = 0.0
            self.current_date = today
            
        self.total_interest_earned += earned_net
        self.daily_pnl += earned_net
        
        msg = f"💰 淨利入帳: {earned_net:.4f} USD\n📈 累計淨利: {self.total_interest_earned:.4f} USD\n📅 今日 PnL: {self.daily_pnl:.4f} USD"
        logging.info(msg.replace('\n', ' | '))
        if earned_net > 0.005: asyncio.create_task(self.send_tg(msg))
        
        if self.daily_pnl < -MAX_DAILY_LOSS and not self._kill_pending:
            self._kill_pending = True
            asyncio.create_task(self.execute_kill_switch(f"單日虧損達硬上限 {-self.daily_pnl:.2f} USD"))

    async def cancel_offer_safely(self, oid):
        self.intentional_cancels.add(oid)
        try:
            if self.ws:
                await self.ws.send(json.dumps([0, "oc", None, {"id": oid}]))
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
            for oid in to_cancel:
                await self.cancel_offer_safely(oid)
            self.active_offers.clear()
        
        await asyncio.sleep(0)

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

            async with self.decision_lock:
                await self.run_logic()

    async def run_logic(self):
        if not self.lender_offers or self._kill_pending: return
        
        sorted_offers = sorted(self.lender_offers.keys())
        current_best_offer = sorted_offers[0] 
        self.rates_window.append(current_best_offer)
        
        if len(self.rates_window) >= 2 and self.rates_window[-2] > 0:
            self.vol_history.append(abs(math.log(current_best_offer / self.rates_window[-2])))
            if len(sorted_offers) >= 3: 
                self.gap_history.append(sorted_offers[2] - sorted_offers[0])
                
        if len(self.vol_history) < 5 or len(self.gap_history) < 5: return

        v_std = max(statistics.stdev(self.vol_history), 1e-12)
        vol_z = (self.vol_history[-1] - statistics.mean(self.vol_history)) / v_std
        g_std = max(statistics.stdev(self.gap_history), 1e-12)
        gap_z = (self.gap_history[-1] - statistics.mean(self.gap_history)) / g_std
        
        alpha = 2 / (EMA_PERIODS + 1)
        self.ema_rate = current_best_offer if self.ema_rate is None else (current_best_offer * alpha) + (self.ema_rate * (1 - alpha))
        
        new_regime = "STABLE"
        if vol_z > 1.5:
            new_regime = "LIQUIDATION" if (current_best_offer - self.ema_rate) < 0 else "EXPANSION"
        
        if new_regime != self.current_regime:
            self.current_regime = new_regime
            self.is_transitioning = True
            self.consecutive_unfilled = 0
            self.last_quote_time = 0
            
            to_cancel = list(self.active_offers.keys())
            for oid in to_cancel:
                await self.cancel_offer_safely(oid)
            self.active_offers.clear()
            
            await asyncio.sleep(1)
            self.is_transitioning = False
            return

        available = self.wallets.get(SYMBOL.replace('f', ''), 0.0)
        active_loans = sum(c["amount"] for c in self.active_credits.values())
        equity = available + active_loans
        
        if self.peak_equity == 0: self.peak_equity = equity
        self.peak_equity = max(self.peak_equity, equity)
        
        if equity > 0 and equity < self.peak_equity * (1 - MAX_DRAWDOWN_PERCENT / 100):
            if not self._kill_pending:
                self._kill_pending = True
                await self.execute_kill_switch("權益回撤達到 5%")
            return

        params = REGIME_CONFIG[self.current_regime]
        dynamic_exposure = params["exposure"] 

        utility = current_best_offer - (LAMBDA_VOL * vol_z**2) - (LAMBDA_GAP * gap_z**2)
        if utility < params["min_utility"]: return
        if time.time() - self.last_quote_time < QUOTE_INTERVAL: return
        
        if len(sorted_offers) >= 3:
            d1, d2, d3 = self.lender_offers[sorted_offers[0]], self.lender_offers[sorted_offers[1]], self.lender_offers[sorted_offers[2]]
            exp_depth = d1 + (0.6 * d2) + (0.36 * d3)
            if exp_depth < MIN_EXP_DEPTH: return

        target_amount = min((equity * dynamic_exposure), MAX_TOTAL_EXPOSURE) - active_loans
        lend_amount = max(0.0, target_amount - RESERVE_AMOUNT)
        lend_amount = min(lend_amount, MAX_SINGLE_LEND, available)
        
        if lend_amount < MIN_LEND_AMOUNT or self.active_offers: return

        # V35: 0.99985 極致比例式讓單 (秒殺對手)
        target_rate = max(0.00000001, current_best_offer * 0.99985) 
        
        self.last_quote_time = time.time()
        self.metrics[self.current_regime]["offers"] += 1
        
        logging.info(f"🚀 [{self.current_regime}] APR:{target_rate*36500:.2f}% | 淨額:{lend_amount:.2f}")
        
        await self.ws.send(json.dumps([
            0, "on", None, {
                "type": "LIMIT",
                "symbol": SYMBOL,
                "amount": str(round(lend_amount, 2)),
                "rate": f"{target_rate:.8f}",
                "period": PERIOD,
                "flags": 64 
            }
        ]))

    async def dynamic_requote_monitor(self):
        last_check_time = time.time()
        while self.is_running and not self._kill_pending:
            await asyncio.sleep(1) 
            current_limit = REGIME_CONFIG[self.current_regime]["requote_sec"]
            
            if time.time() - last_check_time >= current_limit:
                last_check_time = time.time()
                if self.decision_lock.locked() or self.is_transitioning or time.time() < self.cooldown_until or self._kill_pending: 
                    continue
                
                async with self.decision_lock:
                    if self.active_offers and self.lender_offers:
                        best_offer = min(self.lender_offers.keys())
                        # V35: 0.02% 比例式重報價容忍度
                        to_cancel = [oid for oid, o_info in list(self.active_offers.items())
                                     if best_offer > 0 and (abs(best_offer - o_info["rate"]) / best_offer) > 0.0002]
                        for oid in to_cancel:
                            await self.cancel_offer_safely(oid)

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
        while self.is_running and not self.book_initialized:
            await asyncio.sleep(1) 
            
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

bot = HorizonEngineV35()
signal.signal(signal.SIGINT, lambda s, f: bot.stop())
signal.signal(signal.SIGTERM, lambda s, f: bot.stop())

async def main():
    logging.info("🚀 啟動 地平線 (Horizon) - V35 圓滿真理版...")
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