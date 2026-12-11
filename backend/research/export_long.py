"""Read-only: export as much XAUUSD/XAGUSD history as MT5 has (D1, H1, M15), with spread and swap.

Usage (backend folder): .venv\\Scripts\\python.exe research\\export_long.py research\\data_long
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import MetaTrader5 as mt5
import numpy as np

sys.path.insert(0, ".")
from app.config import get_settings  # noqa: E402

out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
s = get_settings()
if not mt5.initialize(s.mt5_path):
    raise SystemExit(f"MT5 initialize failed: {mt5.last_error()}")
meta = {}
try:
    for sym in ("XAUUSD", "XAGUSD"):
        mt5.symbol_select(sym, True)
        i = mt5.symbol_info(sym)
        meta[sym] = dict(point=i.point, tick=i.trade_tick_size, tick_value=i.trade_tick_value,
                         contract=i.trade_contract_size, swap_long=i.swap_long, swap_short=i.swap_short,
                         swap_mode=i.swap_mode, swap_3day=i.swap_rollover3days, spread_now=i.spread)
        for tf, name in (("1440", "TIMEFRAME_D1"), ("60", "TIMEFRAME_H1"), ("15", "TIMEFRAME_M15")):
            parts = []
            for y in range(2008, datetime.now().year + 1):  # yearly chunks: one big range call fails
                for _ in range(3):
                    c = mt5.copy_rates_range(sym, getattr(mt5, name), datetime(y, 1, 1, tzinfo=timezone.utc),
                                             datetime(y + 1, 1, 1, tzinfo=timezone.utc))
                    if c is not None:
                        break
                if c is not None and len(c):
                    parts.append(c)
            r = np.unique(np.concatenate(parts)) if parts else None
            if r is None or not len(r):
                print(sym, tf, "none", mt5.last_error()); continue
            np.savez(out / f"{sym}_{tf}.npz", time=r["time"].astype("f8"), open=r["open"], high=r["high"],
                     low=r["low"], close=r["close"], spread=r["spread"].astype("f8"))
            print(sym, tf, len(r), datetime.utcfromtimestamp(r["time"][0]).date(), "->",
                  datetime.utcfromtimestamp(r["time"][-1]).date(), "median spread pts", np.median(r["spread"][-5000:]))
finally:
    mt5.shutdown()
(out / "meta.json").write_text(json.dumps(meta, indent=1))
print(json.dumps(meta, indent=1))
