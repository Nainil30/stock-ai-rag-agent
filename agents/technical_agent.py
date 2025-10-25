import pandas as pd

class TechnicalAgent:
    def __init__(self):
        self.ema_short = 20
        self.ema_long = 50
        self.breakout_window = 10  # last 10 days high

    def compute_signals(self, price_data):
        df = pd.DataFrame(price_data)
        df = df['Close'] if 'Close' in df else df

        ma50 = df.tail(50).mean()
        ma200 = df.tail(200).mean()
        last = df.iloc[-1]

        ema20 = df.ewm(span=self.ema_short).mean().iloc[-1]
        ema50 = df.ewm(span=self.ema_long).mean().iloc[-1]
        highest = df.iloc[-self.breakout_window:-1].max()

        stage = ("Stage 2 (Uptrend)" if last > ma50 > ma200
                 else "Stage 1 (Base)" if ema20 > ema50 and last < ema20
                 else "Stage 4 (Downtrend)" if last < ema50 < ma200
                 else "Stage 3 (Distribution)")

        breakout = last > highest
        volume_ok = False  # Could integrate volume later

        return {
            "last_price": last,
            "ma50": ma50,
            "ma200": ma200,
            "ema20": ema20,
            "ema50": ema50,
            "breakout": breakout,
            "stage": stage
        }
