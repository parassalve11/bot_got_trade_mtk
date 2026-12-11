"""Replay app/signals/daily.py hour by hour over real MT5 candles and compare with research/gs_daily.py."""
import bisect
import datetime as dt
import sys

import numpy as np

sys.path.insert(0, "research"); sys.path.insert(0, ".")
from gs_daily import Sim, load, s_donchian, s_dow, s_tom  # noqa: E402
from app.signals.daily import DailySettings, daily_exit, daily_state  # noqa: E402

START = dt.datetime(2023, 12, 11, tzinfo=dt.timezone.utc).timestamp()
z = np.load("research/data_long/XAUUSD_60.npz")
H = [dict(time=float(t), open=o, high=h, low=l, close=c) for t, o, h, l, c in
     zip(z["time"], z["open"], z["high"], z["low"], z["close"])]
d = load("XAUUSD")
D = [dict(time=float(t), open=o, high=h, low=l, close=c) for t, o, h, l, c in
     zip(d["time"], d["open"], d["high"], d["low"], d["close"])]
dt_ = [x["time"] for x in D]
sim = Sim("XAUUSD", d)
research = {"friday": s_dow(sim, 4, 1, 1.5, 1), "turn_of_month": s_tom(sim, 1, 5, 2.0),
            "breakout": s_donchian(sim, 20, 10, 2.0, (1,))}
cfgs = {"friday": DailySettings(mode="friday", stop_atr=1.5, hold_days=1),
        "turn_of_month": DailySettings(mode="turn_of_month", stop_atr=2.0, hold_days=5),
        "breakout": DailySettings(mode="breakout", stop_atr=2.0)}
day = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).date()  # noqa: E731
k0 = next(k for k, h in enumerate(H) if h["time"] >= START)
for mode, cfg in cfgs.items():
    bot, pos = [], None
    for k in range(k0, len(H)):
        hours = H[k - 2:k + 1]
        j = bisect.bisect_right(dt_, hours[-1]["time"])
        days = D[max(0, j - 300):j]
        if pos is not None:
            if hours[-1]["low"] <= pos[1]:            # broker stop
                bot[-1]["exit"] = day(hours[-1]["time"]); bot[-1]["how"] = "stop"; pos = None
                continue
            if daily_exit(hours, days, pos[0], cfg):
                bot[-1]["exit"] = day(hours[-1]["time"]); bot[-1]["how"] = "rule"; pos = None
            continue
        st = daily_state(hours, days, 0, cfg)
        if st and st.entry:
            pos = (hours[-1]["time"], st.close - st.stop_dist)
            bot.append(dict(entry=day(hours[-1]["time"]), exit=None))
    ref = [t for t in research[mode] if t["t"] >= START]
    rd = {day(d["time"][t["i"]]) for t in ref}
    bd = {b["entry"] for b in bot}
    print(f"{mode:14} research {len(ref):4} trades, bot {len(bot):4}, same entry day {len(rd & bd)}; "
          f"only research: {sorted(rd - bd)[:6]} only bot: {sorted(bd - rd)[:6]}")
    rx = {day(d["time"][t["i"]]): day(d["time"][min(t['exit'], len(d['time']) - 1)]) for t in ref}
    same_exit = sum(1 for b in bot if b["entry"] in rx and b["exit"] == rx[b["entry"]])
    print(f"{'':14} same exit day too: {same_exit}")
