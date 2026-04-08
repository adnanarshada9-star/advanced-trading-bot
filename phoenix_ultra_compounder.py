import MetaTrader5 as mt5
import pandas as pd, numpy as np, pandas_ta as ta
import time, json, datetime, random, requests, os

SYMBOL = "XAUUSD"
TIMEFRAME = mt5.TIMEFRAME_M1
CHECK_INTERVAL = 20
MAX_DRAWDOWN = 5.0
NEWS_API = "[nfs.faireconomy.media](https://nfs.faireconomy.media/ff_calendar_thisweek.json)"
MEM_FILE = "ai_memory.json"

class GoldenSniperAI:
    def __init__(self):
        self.config = json.load(open("config.json"))
        self.memory = self.load_memory()
        mt5.initialize(login=self.config["ACCOUNT"], password=self.config["PASSWORD"], server=self.config["SERVER"])
        self.last_trade_time = 0
        self.cooldown_until = 0
        print("🧠 Golden Sniper AI + News Shield initialized")

    def load_memory(self):
        if os.path.exists(MEM_FILE):
            return json.load(open(MEM_FILE))
        return {"winrate": 0.55, "recent_pnls": [], "last_update": str(datetime.datetime.utcnow())}

    def save_memory(self):
        json.dump(self.memory, open(MEM_FILE, "w"), indent=2)

    def update_feedback(self, profit):
        arr = self.memory["recent_pnls"]
        arr.append(profit)
        arr = arr[-100:]
        self.memory["recent_pnls"] = arr
        win_rate = (np.array(arr) > 0).mean() if arr else 0.5
        self.memory["winrate"] = 0.8*self.memory["winrate"] + 0.2*win_rate
        self.save_memory()

    def fetch_news(self):
        try:
            data = requests.get(NEWS_API, timeout=5).json()
            now = datetime.datetime.utcnow()
            for e in data:
                if "impact" in e and e["impact"] == "High" and "USD" in e["currency"]:
                    t = datetime.datetime.fromisoformat(e["date"].replace("Z",""))
                    delta = abs((t - now).total_seconds())/60
                    if delta < 30:  # skip 30 min before/after
                        return True
            return False
        except Exception:
            return False

    def get_data(self):
        rates = mt5.copy_rates_from_pos(SYMBOL, TIMEFRAME, 0, 300)
        df = pd.DataFrame(rates)
        df["time"] = pd.to_datetime(df["time"], unit="s")
        df.set_index("time", inplace=True)
        df["ema9"] = ta.ema(df["close"], 9)
        df["ema21"] = ta.ema(df["close"], 21)
        df["rsi"] = ta.rsi(df["close"], 14)
        df["atr"] = ta.atr(df["high"], df["low"], df["close"])
        return df.dropna()

    def kelly_fraction(self):
        w = self.memory["winrate"]
        rr = 1.3  # expected reward-to-risk ratio
        k = max(min(w - (1-w)/rr, 0.1), 0.01)
        return k

    def detect_signal(self, df):
        r = df.iloc[-1]
        side = "BUY" if r.ema9 > r.ema21 else "SELL"
        strength = abs(r.ema9 - r.ema21) / (r.atr or 0.1)
        confidence = np.clip(strength/2, 0, 1)
        reason = f"EMA trend {side} + RSI {r.rsi:.1f}"
        risk = "LOW" if confidence > 0.7 else "MEDIUM" if confidence > 0.4 else "HIGH"
        if (r.rsi > 70 and side=="BUY") or (r.rsi < 30 and side=="SELL"):
            risk = "HIGH"
        return {"signal": side, "confidence": confidence, "reason": reason, "risk": risk}

    def manage_risk(self, acc):
        dd = (acc.balance - acc.equity) / acc.balance * 100
        if dd > MAX_DRAWDOWN:
            self.cooldown_until = time.time() + 1800
            print(f"⚠️ Max DD hit ({dd:.2f}%) — cooldown 30 min.")
            return False
        return True

    def trade(self, decision):
        if time.time() < self.cooldown_until:
            print("⏸️ Cooling period active.")
            return
        if self.fetch_news():
            print("📰 High‑impact news nearby — skipping trade.")
            return
        if time.time() - self.last_trade_time < 60:
            return

        acc = mt5.account_info()
        if not self.manage_risk(acc): return
        tick = mt5.symbol_info_tick(SYMBOL)
        if not tick or tick.ask - tick.bid > 0.3: return

        df = self.get_data()
        kelly = self.kelly_fraction()
        lot = round(acc.balance * kelly / 1000, 2)
        side = decision["signal"]
        price = tick.ask if side=="BUY" else tick.bid
        atr = df.iloc[-1].atr
        sl = price - atr if side=="BUY" else price + atr
        tp = price + atr*1.2 if side=="BUY" else price - atr*1.2

        req = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": SYMBOL,
            "volume": lot,
            "type": mt5.ORDER_TYPE_BUY if side=="BUY" else mt5.ORDER_TYPE_SELL,
            "price": price,
            "sl": sl,
            "tp": tp,
            "magic": 991188,
            "comment": "GoldenSniperAI",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC
        }

        res = mt5.order_send(req)
        self.last_trade_time = time.time()
        if res.retcode == mt5.TRADE_RETCODE_DONE:
            print(f"✅ {side} {SYMBOL} lot {lot} | {decision['reason']} | Conf {decision['confidence']:.2f}")
        else:
            print(f"❌ Trade failed: {res.retcode}")

    def run(self):
        print("Golden Sniper AI running... Ctrl+C to stop.")
        while True:
            try:
                df = self.get_data()
                dec = self.detect_signal(df)
                self.trade(dec)
                self.learn_feedback()  # optional: implement later
                time.sleep(CHECK_INTERVAL)
            except Exception as e:
                print("Loop error:", e)
                time.sleep(30)
