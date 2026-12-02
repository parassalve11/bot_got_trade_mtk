r"""Which "BUY above / SELL below + Target 1 / Target 2" level method works on gold?

Usage (from backend/):  .venv\Scripts\python.exe research\gold_levels.py research\data_gold2y

Data: XAUUSD M15, ~2 years, MT5 server time (day starts 00:00 server = 17:00 New York).
Every method draws, once per day, a BUY-above level with T1/T2 above it and a SELL-below level
with T1/T2 below it, plus a stop. The first M15 close beyond a trigger (between hour `hs` and
20:00) enters at the next open. One trade per day, flat at 23:00.

Exit (the usual way such panels are traded): half closes at T1 and the stop moves to entry;
the other half runs to T2. Result in R (1R = entry-to-stop), after spread
(max(candle spread, median spread)). Stop is assumed hit first if a candle touches stop and target.

Methods (prev = previous server day):
  gann     Gann Square of 9: r = sqrt(reference); BUY above (r+s)^2, T1 (r+2s)^2, T2 (r+3s)^2,
           SELL below (r-s)^2 ...; stop = the reference price. Reference = prev close or the
           price at hour `ref`.
  cam      Camarilla from prev H/L/C. Breakout: BUY above H4, T1/T2 = +1/+2 x (H4-H3), stop H3.
           Reversal: SELL below H3 (after trading above it), T1 = H2... ladder down, stop H4.
  classic  Classic floor pivots: BUY above R1, T1 R2, T2 R3, stop P (mirror for SELL).
  fib      Fibonacci pivots: P +/- 0.382/0.618/1.0 x prev range; BUY above R1, T1 R2, T2 R3, stop P.
  pdhl     Previous-day high/low breakout: T1/T2 = +k / +2k x prev range, stop -k x prev range.
  arb      Asian range (01-09) breakout: T1/T2 = +k / +2k x range width, stop middle of the range.
Pick = first 365 days, check = the rest (unseen).
"""

import itertools
import math
import sys
from pathlib import Path

import numpy as np

z = np.load(Path(sys.argv[1]) / "XAUUSD_15.npz")
O, H, L, C, T = (np.asarray(z[k], float) for k in ("open", "high", "low", "close", "time"))
SP = np.asarray(z["spread"], float) * float(z["point"])
MED = float(np.median(SP))
DAY = (T // 86400).astype(np.int64)
HR = ((T % 86400) // 3600).astype(int)
SPLIT = DAY[0] + 365

days: dict[int, list[int]] = {}
for i, d in enumerate(DAY):
    days.setdefault(int(d), []).append(i)
DAYS = sorted(days)
PREV = {DAYS[k]: DAYS[k - 1] for k in range(1, len(DAYS))}


def daily(dd):
    idx = days[dd]
    return H[idx].max(), L[idx].min(), C[idx[-1]]


def manage(e, d, stop, t1, t2, last):
    """Half at T1 (stop -> entry), half at T2. Returns (R, t1_hit, t2_hit) or None."""
    fill = O[e]
    risk = d * (fill - stop)
    if risk <= 0 or d * (t1 - fill) <= 0:
        return None
    cost = max(SP[e], MED)
    half1 = half2 = None
    sl = stop
    for j in range(e, last + 1):
        hit_sl = (d == 1 and L[j] <= sl) or (d == -1 and H[j] >= sl)
        if hit_sl:
            px = sl if not ((d == 1 and O[j] < sl) or (d == -1 and O[j] > sl)) else O[j]
            if half1 is None:
                half1 = px
            half2 = px
            break
        if half1 is None and ((d == 1 and H[j] >= t1) or (d == -1 and L[j] <= t1)):
            half1 = t1
            sl = fill  # break-even for the runner
        if half1 is not None and ((d == 1 and H[j] >= t2) or (d == -1 and L[j] <= t2)):
            half2 = t2
            break
    else:
        if half1 is None:
            half1 = C[last]
        half2 = C[last]
    pnl = 0.5 * d * (half1 - fill) + 0.5 * d * (half2 - fill) - cost
    return pnl / risk, d * (half1 - t1) >= 0, half2 == t2


def run(levels_for_day, p):
    """levels_for_day(dd) -> dict(buy=(trig, t1, t2, stop), sell=(...)) or None."""
    out = []
    for dd in DAYS:
        lv = levels_for_day(dd)
        if not lv:
            continue
        idx = days[dd]
        last = [i for i in idx if HR[i] < 23]
        if not last:
            continue
        last = last[-1]
        for k, i in enumerate(idx[:-1]):
            if HR[i] < p["hs"] or HR[i] >= 20 or i >= last:
                continue
            side = None
            if p["dir"] >= 0 and lv.get("buy") and C[i] > lv["buy"][0] and (k == 0 or C[idx[k - 1]] <= lv["buy"][0]):
                side, (trig, t1, t2, stop) = 1, lv["buy"]
            elif p["dir"] <= 0 and lv.get("sell") and C[i] < lv["sell"][0] and (k == 0 or C[idx[k - 1]] >= lv["sell"][0]):
                side, (trig, t1, t2, stop) = -1, lv["sell"]
            if side is None:
                continue
            r = manage(i + 1, side, stop, t1, t2, last)
            if r:
                out.append((dd, *r))
            break
    return out


# ---------- level methods ----------
def gann(p):
    def f(dd):
        if dd not in PREV:
            return None
        if p["ref"] == "close":
            ref = daily(PREV[dd])[2]
        else:
            at = [i for i in days[dd] if HR[i] >= p["ref"]]
            if not at:
                return None
            ref = O[at[0]]
        r, s = math.sqrt(ref), p["s"]
        return {"buy": ((r + s) ** 2, (r + 2 * s) ** 2, (r + 3 * s) ** 2, ref),
                "sell": ((r - s) ** 2, (r - 2 * s) ** 2, (r - 3 * s) ** 2, ref)}
    return f


def cam(p):
    def f(dd):
        if dd not in PREV:
            return None
        h, l, c = daily(PREV[dd])
        rg = h - l
        lv = {n: c + m * rg * 1.1 / d for n, m, d in (("H2", 1, 6), ("H3", 1, 4), ("H4", 1, 2))}
        lv |= {n: c - m * rg * 1.1 / d for n, m, d in (("L2", 1, 6), ("L3", 1, 4), ("L4", 1, 2))}
        if p["mode"] == "break":
            st = lv["H4"] - lv["H3"]
            return {"buy": (lv["H4"], lv["H4"] + st, lv["H4"] + 2 * st, lv["H3"]),
                    "sell": (lv["L4"], lv["L4"] - st, lv["L4"] - 2 * st, lv["L3"])}
        # reversal: fade back inside H3 / L3 towards the close
        return {"sell": (lv["H3"], lv["H2"], c, lv["H4"]), "buy": (lv["L3"], lv["L2"], c, lv["L4"])}
    return f


def classic(p):
    def f(dd):
        if dd not in PREV:
            return None
        h, l, c = daily(PREV[dd])
        pp = (h + l + c) / 3
        if p["kind"] == "classic":
            r1, s1, r2, s2 = 2 * pp - l, 2 * pp - h, pp + (h - l), pp - (h - l)
            r3, s3 = h + 2 * (pp - l), l - 2 * (h - pp)
        else:  # fibonacci
            rg = h - l
            r1, r2, r3 = pp + 0.382 * rg, pp + 0.618 * rg, pp + rg
            s1, s2, s3 = pp - 0.382 * rg, pp - 0.618 * rg, pp - rg
        if p["entry"] == "pivot":  # BUY above P, T1 R1, T2 R2, stop S1-mid
            return {"buy": (pp, r1, r2, pp - 0.5 * (r1 - pp)), "sell": (pp, s1, s2, pp + 0.5 * (pp - s1))}
        return {"buy": (r1, r2, r3, pp), "sell": (s1, s2, s3, pp)}
    return f


def pdhl(p):
    def f(dd):
        if dd not in PREV:
            return None
        h, l, _ = daily(PREV[dd])
        k = p["k"] * (h - l)
        return {"buy": (h, h + k, h + 2 * k, h - k), "sell": (l, l - k, l - 2 * k, l + k)}
    return f


def arb(p):
    def f(dd):
        rng = [i for i in days[dd] if 1 <= HR[i] < 9]
        if len(rng) < 24:
            return None
        hi, lo = H[rng].max(), L[rng].min()
        w, mid = hi - lo, (hi + lo) / 2
        return {"buy": (hi, hi + p["k"] * w, hi + 2 * p["k"] * w, mid),
                "sell": (lo, lo - p["k"] * w, lo - 2 * p["k"] * w, mid)}
    return f


COMMON = {"hs": [0, 9, 15], "dir": [1, -1, 0]}
FAMILIES = {
    "gann": (gann, {"ref": ["close", 1, 9, 15], "s": [0.0625, 0.125, 0.1875, 0.25]}),
    "cam": (cam, {"mode": ["break", "rev"]}),
    "classic": (classic, {"kind": ["classic", "fib"], "entry": ["r1", "pivot"]}),
    "pdhl": (pdhl, {"k": [0.15, 0.25, 0.4]}),
    "arb": (arb, {"k": [0.5, 1.0]}),
}


def stats(rows):
    if not rows:
        return None
    r = np.array([x[1] for x in rows])
    eq = np.cumsum(r)
    return {"n": len(r), "t1": np.mean([x[2] for x in rows]), "t2": np.mean([x[3] for x in rows]),
            "net": r.sum(), "dd": float((eq - np.maximum.accumulate(eq)).min())}


def fmt(s):
    return f"n {s['n']:4d} T1 {s['t1']:5.1%} T2 {s['t2']:5.1%} net {s['net']:+7.1f}R dd {s['dd']:+6.1f}"


print(f"XAUUSD M15 {len(DAYS)} days; pick = first 365 days, check = after; median spread {MED:.2f}\n")
best = []
for name, (make, grid) in FAMILIES.items():
    space = grid | COMMON
    keys = list(space)
    res = []
    for combo in itertools.product(*(space[k] for k in keys)):
        p = dict(zip(keys, combo))
        rows = run(make(p), p)
        y1 = stats([x for x in rows if x[0] < SPLIT])
        y2 = stats([x for x in rows if x[0] >= SPLIT])
        if y1 and y2 and y1["n"] >= 60:
            res.append((p, y1, y2))
    ok1 = [r for r in res if r[1]["net"] > 0]
    both = [r for r in ok1 if r[2]["net"] > 0]
    print(f"=== {name}: {len(res)} settings; {len(ok1)} profitable in year 1; {len(both)} of those also in year 2")
    for p, y1, y2 in sorted(res, key=lambda r: -r[1]["net"])[:6]:
        label = ",".join(f"{k}={v}" for k, v in p.items())
        print(f"  {label:42s} Y1 {fmt(y1)} | Y2 {fmt(y2)}")
    best += [(name, *r) for r in res]
    print()

print("=== Overall top 10 by year-1 result (year 2 = unseen check)")
for name, p, y1, y2 in sorted(best, key=lambda r: -r[2]["net"])[:10]:
    label = name + " " + ",".join(f"{k}={v}" for k, v in p.items())
    print(f"  {label:50s} Y1 {fmt(y1)} | Y2 {fmt(y2)}")
