"""Gold/silver low-frequency strategy search on D1 bars (2026-12-11).

Picks settings on the DESIGN period only, then reports the UNSEEN period (2020+).
Costs: spread on every trade (bar spread, floored at a realistic minimum) + overnight swap.
Results are in R, where 1R = the trade's stop distance (the bot sizes every trade on this).

Usage (backend folder): .venv\\Scripts\\python.exe research\\gs_daily.py research\\data_long
"""
import json
import sys
from datetime import datetime, timezone
from itertools import product
from pathlib import Path

import numpy as np

DATA = Path(sys.argv[1] if len(sys.argv) > 1 else "research/data_long")
META = json.loads((DATA / "meta.json").read_text())
SPLIT = datetime(2020, 1, 1, tzinfo=timezone.utc).timestamp()
# Minimum round-trip cost in points (demo spreads can be unrealistically low in old bars).
FLOOR = {"XAUUSD": 25, "XAGUSD": 20}


def load(sym, tf="1440"):
    z = np.load(DATA / f"{sym}_{tf}.npz")
    d = {k: z[k] for k in ("time", "open", "high", "low", "close", "spread")}
    t = d["time"].astype("i8")
    d["dt"] = [datetime.fromtimestamp(x, timezone.utc) for x in t]
    d["dow"] = np.array([x.weekday() for x in d["dt"]])
    d["year"] = np.array([x.year for x in d["dt"]])
    d["month"] = np.array([x.month for x in d["dt"]])
    h, l, c = d["high"], d["low"], d["close"]
    pc = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))
    atr = np.full(len(c), np.nan)
    atr[13] = tr[:14].mean()
    for i in range(14, len(c)):
        atr[i] = (atr[i - 1] * 13 + tr[i]) / 14
    d["atr"] = atr
    return d


def sma(x, n):
    out = np.full(len(x), np.nan)
    cs = np.cumsum(np.r_[0, x])
    out[n - 1:] = (cs[n:] - cs[:-n]) / n
    return out


def rsi(c, n):
    diff = np.diff(c, prepend=c[0])
    up, dn = np.maximum(diff, 0), np.maximum(-diff, 0)
    au, ad = np.zeros(len(c)), np.zeros(len(c))
    au[n], ad[n] = up[1:n + 1].mean(), dn[1:n + 1].mean()
    for i in range(n + 1, len(c)):
        au[i] = (au[i - 1] * (n - 1) + up[i]) / n
        ad[i] = (ad[i - 1] * (n - 1) + dn[i]) / n
    r = 100 - 100 / (1 + au / np.maximum(ad, 1e-12))
    r[:n] = np.nan
    return r


class Sim:
    def __init__(self, sym, d):
        self.sym, self.d, self.m = sym, d, META[sym]
        self.pt = self.m["point"]

    def cost(self, i):
        return max(self.d["spread"][i], FLOOR[self.sym]) * self.pt

    def swap(self, side, i, j):
        """Swap in price units for holding from open of bar i to open of bar j (rollover at each new bar)."""
        if j <= i:
            return 0.0
        per = (self.m["swap_long"] if side > 0 else self.m["swap_short"]) * self.pt  # swap_mode 1 = points
        nights = 0
        for k in range(i, j):
            nights += 3 if self.d["dow"][k] == (self.m["swap_3day"] - 1) % 7 else 1  # MT5: Sunday=0
        return per * nights

    def trade(self, i, side, stop, exit_fn, max_days=60):
        """Enter at open of bar i. Stop checked on each bar's range (gap through = fill at open).
        exit_fn(k) -> True means exit at the open of bar k+1 (decided on bar k's close)."""
        d = self.d
        o, h, l = d["open"], d["high"], d["low"]
        n = len(o)
        e = o[i]
        sp = e - side * stop
        for k in range(i, min(n, i + max_days)):
            if k > i and (side > 0 and o[k] <= sp or side < 0 and o[k] >= sp):
                return self._res(i, side, stop, e, o[k], k, k)
            if side > 0 and l[k] <= sp or side < 0 and h[k] >= sp:
                return self._res(i, side, stop, e, sp, k, k + 1)
            if exit_fn(k):
                if k + 1 >= n:
                    return None
                return self._res(i, side, stop, e, o[k + 1], k + 1, k + 1)
        k = min(n - 1, i + max_days)
        return self._res(i, side, stop, e, o[k], k, k)

    def _res(self, i, side, stop, e, x, k_exit, k_roll):
        pnl = side * (x - e) - self.cost(i) + self.swap(side, i, k_roll)
        return dict(i=i, side=side, r=pnl / stop, t=self.d["time"][i], year=self.d["year"][i], exit=k_exit)


def stats(trades, lo=None, hi=None):
    tr = [t for t in trades if (lo is None or t["t"] >= lo) and (hi is None or t["t"] < hi)]
    if not tr:
        return dict(n=0, R=0.0, pf=0.0, win=0.0, dd=0.0, yrs="0/0")
    r = np.array([t["r"] for t in tr])
    eq = np.cumsum(r)
    dd = float(np.max(np.maximum.accumulate(np.r_[0, eq])[1:] - eq)) if len(eq) else 0
    g, b = r[r > 0].sum(), -r[r < 0].sum()
    years = {}
    for t in tr:
        years[t["year"]] = years.get(t["year"], 0) + t["r"]
    pos = sum(v > 0 for v in years.values())
    return dict(n=len(r), R=round(float(r.sum()), 1), pf=round(g / b, 2) if b else 99.0,
                win=round(float((r > 0).mean() * 100)), dd=round(dd, 1), yrs=f"{pos}/{len(years)}")


def run_no_overlap(sim, signals):
    """signals: list of (i, side, stop, exit_fn, max_days); skip a signal while a trade is open."""
    out, busy = [], -1
    for i, side, stop, fn, md in signals:
        if i <= busy or not np.isfinite(stop) or stop <= 0:
            continue
        r = sim.trade(i, side, stop, fn, md)
        if r:
            out.append(r)
            busy = r["exit"] - 1 if r["exit"] > i else i
    return out


# ---------------- strategies (signal decided on bar i-1 close, entry at bar i open) -------------
def s_dow(sim, dow, side, stop_atr, hold):
    d = sim.d
    sig = []
    for i in range(20, len(d["open"])):
        if d["dow"][i] == dow:
            sig.append((i, side, stop_atr * d["atr"][i - 1], (lambda k, i=i: k >= i + hold - 1), hold + 1))
    return run_no_overlap(sim, sig)


def s_tom(sim, offset, hold, stop_atr, side=1):
    """Enter at the open of the trading day `offset` days before the month's first trading day."""
    d = sim.d
    first = [i for i in range(1, len(d["open"])) if d["month"][i] != d["month"][i - 1]]
    sig = []
    for f in first:
        i = f - offset
        if i > 20:
            sig.append((i, side, stop_atr * d["atr"][i - 1], (lambda k, i=i: k >= i + hold - 1), hold + 1))
    return run_no_overlap(sim, sig)


def s_rsi2(sim, thr, trend, exit_n, stop_atr, sides, max_days):
    d = sim.d
    c = d["close"]
    r2, s200, sx = rsi(c, 2), sma(c, trend), sma(c, exit_n)
    sig = []
    for i in range(trend + 1, len(c)):
        j = i - 1
        if 1 in sides and c[j] > s200[j] and r2[j] < thr:
            sig.append((i, 1, stop_atr * d["atr"][j], (lambda k: c[k] > sx[k]), max_days))
        elif -1 in sides and c[j] < s200[j] and r2[j] > 100 - thr:
            sig.append((i, -1, stop_atr * d["atr"][j], (lambda k: c[k] < sx[k]), max_days))
    return run_no_overlap(sim, sig)


def s_donchian(sim, n_in, n_out, stop_atr, sides):
    d = sim.d
    h, l, c = d["high"], d["low"], d["close"]
    hi_in = np.array([h[max(0, j - n_in + 1):j + 1].max() for j in range(len(c))])
    lo_in = np.array([l[max(0, j - n_in + 1):j + 1].min() for j in range(len(c))])
    lo_out = np.array([l[max(0, j - n_out + 1):j + 1].min() for j in range(len(c))])
    hi_out = np.array([h[max(0, j - n_out + 1):j + 1].max() for j in range(len(c))])
    sig = []
    for i in range(n_in + 2, len(c)):
        j = i - 1
        if 1 in sides and c[j] >= hi_in[j - 1] and c[j - 1] < hi_in[j - 2]:
            sig.append((i, 1, stop_atr * d["atr"][j], (lambda k: c[k] < lo_out[k - 1]), 250))
        elif -1 in sides and c[j] <= lo_in[j - 1] and c[j - 1] > lo_in[j - 2]:
            sig.append((i, -1, stop_atr * d["atr"][j], (lambda k: c[k] > hi_out[k - 1]), 250))
    return run_no_overlap(sim, sig)


def s_nr(sim, nr, hold, sides, trend):
    """Narrow-range day (smallest range of last `nr`) then trade the next day's close direction
    beyond it: entry next open if prior close in top/bottom half; stop = NR bar range."""
    d = sim.d
    h, l, c = d["high"], d["low"], d["close"]
    rng = h - l
    s = sma(c, trend) if trend else None
    sig = []
    for i in range(max(nr, trend or 0) + 2, len(c)):
        j = i - 1
        if rng[j] > rng[j - nr + 1:j + 1].min():
            continue
        up = c[j] > (h[j] + l[j]) / 2
        side = 1 if up else -1
        if side not in sides or (trend and (c[j] - s[j]) * side < 0):
            continue
        sig.append((i, side, max(rng[j], 0.5 * d["atr"][j]), (lambda k, i=i: k >= i + hold - 1), hold + 1))
    return run_no_overlap(sim, sig)


def grid():
    yield from (("dow", dict(dow=w, side=s, stop_atr=a, hold=hd))
                for w, s, a, hd in product(range(5), (1, -1), (1.5, 3.0), (1,)))
    yield from (("tom", dict(offset=o, hold=hd, stop_atr=a))
                for o, hd, a in product((1, 2, 3), (2, 3, 4, 5), (2.0, 3.0)))
    yield from (("rsi2", dict(thr=t, trend=tr, exit_n=e, stop_atr=a, sides=sd, max_days=10))
                for t, tr, e, a, sd in product((5, 10, 20), (100, 200), (5,), (2.5, 4.0), ((1,), (-1,), (1, -1))))
    yield from (("donchian", dict(n_in=n, n_out=m, stop_atr=a, sides=sd))
                for n, m, a, sd in product((20, 55, 100), (10, 20), (2.0, 3.0), ((1,), (-1,), (1, -1))) if m < n)
    yield from (("nr", dict(nr=n, hold=hd, sides=sd, trend=tr))
                for n, hd, sd, tr in product((4, 7), (1, 3), ((1,), (-1,), (1, -1)), (0, 50)))


FN = dict(dow=s_dow, tom=s_tom, rsi2=s_rsi2, donchian=s_donchian, nr=s_nr)

if __name__ == "__main__":
    rows = []
    for sym in ("XAUUSD", "XAGUSD"):
        d = load(sym)
        sim = Sim(sym, d)
        print(sym, "D1", d["dt"][0].date(), "->", d["dt"][-1].date(), "bars", len(d["open"]))
        for name, p in grid():
            tr = FN[name](sim, **p)
            a, b = stats(tr, hi=SPLIT), stats(tr, lo=SPLIT)
            rows.append(dict(sym=sym, strat=name, p=p, design=a, unseen=b))
    Path(DATA / "gs_daily_results.json").write_text(json.dumps(rows, default=str))
    print(f"\n{len(rows)} settings tested. Design-period winners (pick rule: design PF>=1.3, n>=30,"
          " >=60% years positive), then their UNSEEN result:\n")
    for r in sorted(rows, key=lambda r: -r["design"]["R"]):
        a, b = r["design"], r["unseen"]
        y, t = (int(x) for x in a["yrs"].split("/"))
        if a["pf"] >= 1.3 and a["n"] >= 30 and t and y / t >= 0.6:
            print(f"{r['sym']} {r['strat']:8} {json.dumps(r['p']):80} | design n={a['n']:4} R={a['R']:6} "
                  f"PF={a['pf']:4} yrs={a['yrs']:5} | UNSEEN n={b['n']:4} R={b['R']:6} PF={b['pf']:4} "
                  f"win={b['win']}% dd={b['dd']} yrs={b['yrs']}")
