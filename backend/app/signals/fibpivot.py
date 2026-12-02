"""Gold Fibonacci pivot "BUY above / SELL below" levels (research/gold_levels.py "classic kind=fib",
mql5/FibPivotLevels.mq5, pine/gold_fib_pivot_levels.pine).

Levels from the previous MT5 server day: P = (H+L+C)/3, range = H-L,
BUY above R1 = P + 0.382 range (Target 1 = R2 = P + 0.618 range, Target 2 = R3 = P + range),
SELL below S1 = P - 0.382 range (Target 1 = S2, Target 2 = S3). Stop = P.
The FIRST candle of the day (from `entry_from` until `entry_until`, server time) that closes across
R1 / S1 decides: one trade a day. Flat on the candle that ends `exit_hour` - `exit_early_min`.

The bot runs it as two split streams on the same signal: `target="t1"` and `target="t2"`, each at
half the risk (the executor never moves a stop after the fill, so there is no break-even step).
Research, 2 years XAUUSD M15 (spread included): both halves together 432 days, +28.1R,
year 1 +14.2R / year 2 +13.9R, worst drawdown -7.5R.
Pure maths. Bar times are the bot's UTC times; `server_offset` (seconds) turns them back into
MT5 server time (the client subtracted exactly this offset).
"""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class FibPivotSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    target: Literal["t1", "t2"] = "t1"
    entry_from: int = Field(default=0, ge=0, le=23)
    entry_until: int = Field(default=20, ge=1, le=24)
    exit_hour: int = Field(default=23, ge=1, le=24)
    exit_early_min: int = Field(default=15, ge=0, le=120)
    trade_dir: Literal["Long & Short", "Long only", "Short only"] = "Long & Short"
    min_prev_bars: int = Field(default=40, ge=1)   # previous day must be (nearly) complete


@dataclass(frozen=True)
class FibLevels:
    pivot: float
    r1: float
    r2: float
    r3: float
    s1: float
    s2: float
    s3: float


def fib_levels(high: float, low: float, close: float) -> FibLevels:
    p = (high + low + close) / 3
    rg = high - low
    return FibLevels(p, p + 0.382 * rg, p + 0.618 * rg, p + rg, p - 0.382 * rg, p - 0.618 * rg, p - rg)


@dataclass(frozen=True)
class FibPivotState:
    day: int                    # server-time day number of the newest closed candle
    close: float
    levels: FibLevels | None    # None until a previous day is available
    entry: str | None           # "LONG" / "SHORT" on the day's first trigger candle
    stop: float | None
    target: float | None        # T1 or T2, per settings
    exit_now: bool              # this candle is the last one to hold a trade today


def fibpivot_state(bars: list[dict], seconds: int, server_offset: int,
                   cfg: FibPivotSettings | None = None) -> FibPivotState | None:
    """Evaluate the newest CLOSED candle. `bars` oldest first, `seconds` = candle length."""
    cfg = cfg or FibPivotSettings()
    if not bars:
        return None
    srv = [b["time"] + server_offset for b in bars]
    days = [int(t // 86400) for t in srv]
    day = days[-1]
    last = bars[-1]
    exit_now = srv[-1] % 86400 + seconds >= cfg.exit_hour * 3600 - cfg.exit_early_min * 60
    earlier_days = [d for d in days if d < day]
    if not earlier_days:
        return FibPivotState(day, last["close"], None, None, None, None, exit_now)
    prev_day = max(earlier_days)
    prev = [b for b, d in zip(bars, days) if d == prev_day]
    if len(prev) < cfg.min_prev_bars:
        return FibPivotState(day, last["close"], None, None, None, None, exit_now)
    lv = fib_levels(max(b["high"] for b in prev), min(b["low"] for b in prev), prev[-1]["close"])

    today = [k for k, d in enumerate(days) if d == day]
    hour = lambda k: int((srv[k] % 86400) // 3600)  # noqa: E731
    long_ok, short_ok = cfg.trade_dir != "Short only", cfg.trade_dir != "Long only"
    entry = None
    if not exit_now:
        for pos, k in enumerate(today):
            if not cfg.entry_from <= hour(k) < cfg.entry_until:
                continue
            c = bars[k]["close"]
            before = bars[today[pos - 1]]["close"] if pos else None
            up = c > lv.r1 and (before is None or before <= lv.r1)
            down = c < lv.s1 and (before is None or before >= lv.s1)
            side = "LONG" if up and long_ok else "SHORT" if down and short_ok else None
            if side:  # the day's first trigger decides; act only if it is the newest candle
                entry = side if k == len(bars) - 1 else None
                break
    target = None
    if entry:
        target = (lv.r2 if cfg.target == "t1" else lv.r3) if entry == "LONG" else \
                 (lv.s2 if cfg.target == "t1" else lv.s3)
    return FibPivotState(day, last["close"], lv, entry, lv.pivot if entry else None, target, exit_now)
