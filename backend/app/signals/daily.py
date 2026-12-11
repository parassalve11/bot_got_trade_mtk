"""Gold daily-bar strategies (research/gs_daily.py, 2026-12-11). Run on a 1-hour stream.

Three modes, each BUY only, stop = `stop_atr` x ATR(14) of the completed daily candles, no target:
  friday         BUY on Friday, sell at the start of the next trading day (Monday).
                 Unseen 2020-2026: 352 trades, +20.2R, PF 1.36; 18 of 19 years positive since 2008.
  turn_of_month  BUY on the month's last trading day, sell after `hold_days` trading days.
                 Unseen 2020-2026: 83 trades, +13.8R, PF 1.69.
  breakout       BUY when a daily close makes a new `entry_len`-day high; sell after a daily
                 close below the lowest low of the previous `exit_len` days.
                 Unseen 2020-2026: 29 trades, +14.5R, PF 2.19.
The research entered at the daily open; the bot enters at the close of the day's first 1-hour
candle. Day boundaries and weekdays come from the broker's daily candles, so the fixed
MT5_SERVER_UTC_OFFSET_SECONDS cannot shift them by an hour in US summer time.
Pure maths (no MT5 / DB / clock); bars are oldest first.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DailySettings(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    mode: Literal["friday", "turn_of_month", "breakout"] = "friday"
    stop_atr: float = Field(default=1.5, gt=0)
    hold_days: int = Field(default=1, ge=1, le=30)      # friday / turn_of_month
    entry_len: int = Field(default=20, ge=2, le=250)    # breakout
    exit_len: int = Field(default=10, ge=2, le=250)     # breakout
    atr_len: int = Field(default=14, ge=2, le=100)


@dataclass(frozen=True)
class DailyState:
    close: float            # close of the newest closed 1-hour candle
    new_day: bool           # that candle is the first of a trading day
    atr: float
    entry: str | None       # "LONG" when a trade should open on this candle
    stop_dist: float
    reason: str


def _server_date(t: float, offset: int):
    return datetime.fromtimestamp(t + offset, timezone.utc).date()


def _atr(days: list[dict], n: int) -> float | None:
    if len(days) < n + 1:
        return None
    tr = [days[0]["high"] - days[0]["low"]]
    for a, b in zip(days, days[1:]):
        tr.append(max(b["high"] - b["low"], abs(b["high"] - a["close"]), abs(b["low"] - a["close"])))
    v = sum(tr[:n]) / n
    for x in tr[n:]:
        v = (v * (n - 1) + x) / n
    return v


def _split(hours: list[dict], days: list[dict]):
    """Today's daily candle (the one the newest closed hour belongs to) and the completed days before it."""
    last = hours[-1]["time"]
    today = [d for d in days if d["time"] <= last]
    if not today:
        return None, []
    return today[-1], today[:-1]


def daily_state(hours: list[dict], days: list[dict], server_offset: int,
                cfg: DailySettings | None = None) -> DailyState | None:
    """Signal on the newest CLOSED 1-hour candle. `days` = daily candles (the last may be forming)."""
    cfg = cfg or DailySettings()
    if len(hours) < 2:
        return None
    today, done = _split(hours, days)
    need = max(cfg.atr_len + 1, cfg.entry_len + 2 if cfg.mode == "breakout" else 0)
    if today is None or len(done) < need:
        return None
    atr = _atr(done, cfg.atr_len)
    close = hours[-1]["close"]
    new_day = hours[-2]["time"] < today["time"] <= hours[-1]["time"]
    entry, reason = None, ""
    if new_day:
        date = _server_date(today["time"], server_offset)
        if cfg.mode == "friday" and date.weekday() == 4:
            entry, reason = "LONG", "Friday gold BUY"
        elif cfg.mode == "turn_of_month":
            nxt = date.toordinal() + (3 if date.weekday() == 4 else 1)  # next weekday
            if datetime.fromordinal(nxt).month != date.month:
                entry, reason = "LONG", f"Turn of month BUY (last trading day of {date:%B})"
        elif cfg.mode == "breakout":
            c, h = [d["close"] for d in done], [d["high"] for d in done]
            n = cfg.entry_len
            top, prev_top = max(h[-n - 1:-1]), max(h[-n - 2:-2])
            if c[-1] >= top and c[-2] < prev_top:
                entry, reason = "LONG", f"Daily close {c[-1]:.2f} at a new {n}-day high (above {top:.2f})"
    return DailyState(close, new_day, atr, entry, cfg.stop_atr * atr, reason)


def daily_exit(hours: list[dict], days: list[dict], entry_hour_time: float,
               cfg: DailySettings | None = None) -> str | None:
    """Reason to close an open trade on the newest closed 1-hour candle, or None.

    `entry_hour_time` = open time of the 1-hour candle the trade was entered on.
    """
    cfg = cfg or DailySettings()
    today, done = _split(hours, days)
    if today is None:
        return None
    entry_day = [d for d in days if d["time"] <= entry_hour_time]
    if not entry_day:
        return None
    held = [d for d in done if d["time"] >= entry_day[-1]["time"]]  # completed days since entry
    if cfg.mode in ("friday", "turn_of_month"):
        if len(held) >= cfg.hold_days:
            return f"held {len(held)} trading day{'s' if len(held) > 1 else ''}"
        return None
    if held and len(done) > cfg.exit_len:
        floor = min(d["low"] for d in done[-cfg.exit_len - 1:-1])
        if done[-1]["close"] < floor:
            return f"daily close below the {cfg.exit_len}-day low {floor:.2f}"
    return None
