"""ab_xauusd exit check (2026-12-11): day-end exit (live) vs take-profit / breakeven / partial.
Rules as app/signals/asianbreak.py: range 01-09 server, first close beyond it 09-17, entry next
open, stop = range middle, flat at 22:45. If one candle touches both stop and target, stop first.
Usage: python research/ab_tp.py [15|60]"""
import sys
from collections import defaultdict

import numpy as np

TF = sys.argv[1] if len(sys.argv) > 1 else "15"
sys.argv = sys.argv[:1]
sys.path.insert(0, "research")
from gs_meanrev import DATA, FLOOR, META  # noqa: E402

z = np.load(f"{DATA}/XAUUSD_{TF}.npz")
o, h, l, c = z["open"], z["high"], z["low"], z["close"]
t = z["time"].astype(int)
day, sec = t // 86400, t % 86400
bar = int(np.median(np.diff(t[:500])))
cost = np.maximum(z["spread"], FLOOR["XAUUSD"]) * META["XAUUSD"]["point"]

trades = []  # (time, side, entry, stop, i_entry, i_last)
for d in np.unique(day):
    a, b = np.searchsorted(day, d), np.searchsorted(day, d, side="right")
    idx = np.arange(a, b)
    hr = sec[idx] // 3600
    rng = idx[(hr >= 1) & (hr < 9)]
    if len(rng) < 8 * 3600 // bar * 0.9:
        continue
    hi, lo = h[rng].max(), l[rng].min()
    win = idx[(hr >= 9) & (hr < 17)]
    for i in win:
        if sec[i] + bar >= 22 * 3600 + 45 * 60:
            break
        if c[i] > hi or c[i] < lo:
            side = 1 if c[i] > hi else -1
            j = i + 1
            if j >= b:
                break
            last = [k for k in idx if k >= j and sec[k] + bar <= 22 * 3600 + 45 * 60]
            if not last:
                break
            trades.append((t[i], side, o[j], (hi + lo) / 2, j, last[-1]))
            break


def sim(tr, mode, x):
    tm, s, e, st, j, last = tr
    risk = abs(e - st)
    if risk <= 0:
        return None
    sp = cost[j] / risk
    stop, part, booked = st, 1.0, 0.0
    for k in range(j, last + 1):
        lo_r = (l[k] - e) / risk * s if s > 0 else (e - h[k]) / risk
        hi_r = (h[k] - e) / risk if s > 0 else (e - l[k]) / risk
        stop_r = (stop - e) / risk * s
        if lo_r <= stop_r:
            return booked + part * stop_r - sp
        if mode == "tp" and hi_r >= x:
            return x - sp
        if mode == "be" and hi_r >= x:
            stop = e
        if mode == "half" and part == 1.0 and hi_r >= x:
            booked, part, stop = 0.5 * x, 0.5, e
    return booked + part * (c[last] - e) * s / risk - sp


modes = [("day end (live)", "none", 0)] + [(f"TP {x}R", "tp", x) for x in (0.5, 1, 1.5, 2, 3, 4)] + \
    [(f"breakeven at {x}R", "be", x) for x in (1, 1.5, 2, 3)] + [(f"half at {x}R, rest BE", "half", x) for x in (1, 2)]
split = np.datetime64("2024-09-01") if TF == "15" else np.datetime64("2018-01-01")
print(f"gold M{TF}  trades {len(trades)}  ({np.datetime64(int(trades[0][0]),'s')} .. {np.datetime64(int(trades[-1][0]),'s')})")
print(f"{'exit':24s} {'win%':>5s} {'avgWin':>6s} {'total':>7s} {'design':>7s} {'unseen':>7s} {'PF':>5s} {'maxDD':>6s} yrs+")
for name, m, x in modes:
    r = [(tr[0], sim(tr, m, x)) for tr in trades]
    r = [(a, b) for a, b in r if b is not None]
    v = np.array([b for _, b in r])
    dsg = sum(b for a, b in r if np.datetime64(int(a), "s") < split)
    yr = defaultdict(float)
    for a, b in r:
        yr[str(np.datetime64(int(a), "s"))[:4]] += b
    eq = np.cumsum(v)
    dd = (eq - np.maximum.accumulate(np.concatenate([[0], eq]))[1:]).min()
    pf = v[v > 0].sum() / -v[v < 0].sum()
    print(f"{name:24s} {100*(v>0).mean():5.1f} {v[v>0].mean():6.2f} {v.sum():7.1f} {dsg:7.1f} {v.sum()-dsg:7.1f} {pf:5.2f} {dd:6.1f} {sum(1 for y in yr.values() if y>0)}/{len(yr)}")
    if m == "none" or (m == "tp" and x in (1, 2)):
        print("   per year:", " ".join(f"{y}:{yr[y]:+.1f}" for y in sorted(yr)))
