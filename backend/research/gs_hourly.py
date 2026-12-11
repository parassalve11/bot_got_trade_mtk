"""Gold/silver: time-of-day windows (H1) and gold/silver ratio reversion (D1). 2026-12-11.

Same rules as gs_daily.py: choose on DESIGN (before 2020), judge on UNSEEN (2020+), costs included.

Usage (backend folder): .venv\\Scripts\\python.exe research\\gs_hourly.py research\\data_long
"""
import json
import sys
from itertools import product

import numpy as np

sys.path.insert(0, "research")
from gs_daily import DATA, FLOOR, META, SPLIT, Sim, load, run_no_overlap, stats  # noqa: E402


# ---------------- time-of-day windows on H1 ----------------
def windows(sym):
    h1 = load(sym, "60")
    d1 = load(sym)
    pt = META[sym]["point"]
    day_atr = dict(zip((d1["time"] // 86400).astype(int), np.r_[np.nan, d1["atr"][:-1]]))  # yesterday's ATR
    t = h1["time"].astype(int)
    day = t // 86400
    hour = (t % 86400) // 3600
    o, hi, lo = h1["open"], h1["high"], h1["low"]
    cost = np.maximum(h1["spread"], FLOOR[sym]) * pt
    idx = {}
    for i, (dd, hh) in enumerate(zip(day, hour)):
        idx[(dd, hh)] = i
    rows = []
    for a, length, side, stop_k in product(range(24), (1, 2, 3, 4, 6, 8), (1, -1), (0.5,)):
        b = a + length
        if b > 23:  # stay inside one server day (no swap)
            continue
        trades = []
        for dd in np.unique(day):
            i, j = idx.get((dd, a)), idx.get((dd, b))
            atr = day_atr.get(dd)
            if i is None or j is None or not atr or not np.isfinite(atr):
                continue
            e, stop = o[i], stop_k * atr
            sp = e - side * stop
            x = o[j]
            for k in range(i, j):
                if side > 0 and lo[k] <= sp or side < 0 and hi[k] >= sp:
                    x = sp
                    break
            r = (side * (x - e) - cost[i]) / stop
            trades.append(dict(r=r, t=t[i], year=h1["year"][i], i=i, side=side))
        rows.append(dict(sym=sym, strat="window", p=dict(start_hour=a, hours=length, side=side, stop=stop_k),
                         design=stats(trades, hi=SPLIT), unseen=stats(trades, lo=SPLIT)))
    return rows, (h1["dt"][0].date(), h1["dt"][-1].date())


# ---------------- gold/silver ratio reversion on D1 ----------------
def ratio():
    g, s = load("XAUUSD"), load("XAGUSD")
    common = np.intersect1d(g["time"], s["time"])
    gi = {t: i for i, t in enumerate(g["time"])}
    si = {t: i for i, t in enumerate(s["time"])}
    lr = np.array([np.log(g["close"][gi[t]] / s["close"][si[t]]) for t in common])
    rows = []
    for look, k, leg, stop_atr in product((60, 120, 250), (1.5, 2.0, 2.5), ("XAGUSD", "XAUUSD"), (3.0,)):
        mu = np.array([lr[max(0, j - look + 1):j + 1].mean() for j in range(len(lr))])
        sd = np.array([lr[max(0, j - look + 1):j + 1].std() for j in range(len(lr))])
        z = (lr - mu) / np.where(sd > 0, sd, np.nan)
        d = g if leg == "XAUUSD" else s
        sim = Sim(leg, d)
        m = gi if leg == "XAUUSD" else si
        zmap = {m[t]: z[n] for n, t in enumerate(common)}
        sig = []
        for n in range(look + 1, len(common)):
            j = m[common[n - 1]]  # signal bar (close known)
            i = m[common[n]]      # entry bar
            zz = z[n - 1]
            if not np.isfinite(zz) or abs(zz) < k:
                continue
            # High ratio = silver cheap vs gold: buy silver / sell gold. Low ratio: the opposite.
            side = (1 if zz > 0 else -1) * (1 if leg == "XAGUSD" else -1)
            sign = 1 if zz > 0 else -1
            sig.append((i, side, stop_atr * d["atr"][j],
                        (lambda kk, sign=sign: np.isfinite(zmap.get(kk, np.nan)) and zmap[kk] * sign <= 0), 60))
        tr = run_no_overlap(sim, sig)
        rows.append(dict(sym=leg, strat="ratio", p=dict(lookback=look, z=k, stop_atr=stop_atr),
                         design=stats(tr, hi=SPLIT), unseen=stats(tr, lo=SPLIT)))
    return rows


def show(rows, title, n_min):
    print(f"\n== {title}: {len(rows)} settings. Design winners (PF>=1.3, n>={n_min}, >=60% years +) -> UNSEEN ==")
    for r in sorted(rows, key=lambda r: -r["design"]["R"]):
        a, b = r["design"], r["unseen"]
        y, t = (int(x) for x in a["yrs"].split("/"))
        if a["pf"] >= 1.3 and a["n"] >= n_min and t and y / t >= 0.6:
            print(f"{r['sym']} {r['strat']:7} {json.dumps(r['p']):58} | design n={a['n']:4} R={a['R']:6} "
                  f"PF={a['pf']:4} yrs={a['yrs']:5} | UNSEEN n={b['n']:4} R={b['R']:6} PF={b['pf']:4} "
                  f"win={b['win']}% dd={b['dd']} yrs={b['yrs']}")


if __name__ == "__main__":
    allrows = []
    for sym in ("XAUUSD", "XAGUSD"):
        rows, span = windows(sym)
        print(sym, "H1", span)
        show(rows, f"{sym} time-of-day windows", 300)
        allrows += rows
    rr = ratio()
    show(rr, "gold/silver ratio", 15)
    allrows += rr
    (DATA / "gs_hourly_results.json").write_text(json.dumps(allrows, default=str))
