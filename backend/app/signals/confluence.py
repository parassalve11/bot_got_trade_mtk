"""Confluence7: "every condition must agree" trend pullback (mql5/Confluence7.mq5, gold M5).

BUY needs ALL of (SELL = mirror), evaluated on the newest CLOSED candle:
  C1 higher TF (H1 for M5): close > EMA200 and EMA50 > EMA200          (big trend up)   [use_c1]
  C2 middle TF (M15 for M5): EMA20 > EMA50                              (medium trend up)
  C3 VWAP: close above today's VWAP (server day, tick volume)          (buyers in control today)
  C4 ADX(14) >= adx_min and +DI > -DI                                   (trend has strength)
  C5 RSI(14) dipped below rsi_dip in the 6 candles before this one     (bought a dip)
  C6 RSI(14) crosses back above 50 on this candle
  C7 bullish candle closing above the previous candle's high
  C8 server time of the candle close between session_from and session_to, max `max_day` trades a day
Stop: lowest low of the last 6 candles - 0.1 ATR(14), kept within 0.7..3 ATR. Target `target_r` x risk.
Exit: target / stop at the broker, or after `hold_min` minutes, or at 22:55 server time.

Research (MT5 Strategy Tester, XAUUSD M5, strict, fixed 3R): 2023-24 +1.6R, 2024-25 +26.0R,
2025-26 real ticks +24.6R (82 trades, PF 1.54, max drawdown 7.5R).

Indicators follow MetaTrader 5's built-ins exactly (iMA EMA seeded with the first price, iRSI Wilder
smoothing seeded with a simple average, iATR simple average of true range, iADX with EMA smoothing),
so the bot sees the same values the tester did. Pure maths. Bar times are the bot's UTC times;
`server_offset` (seconds) turns them back into MT5 server time.
"""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ConfluenceSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    use_c1: bool = True
    adx_min: float = Field(default=20, ge=0, le=100)
    rsi_dip: float = Field(default=40, gt=0, lt=50)
    target_r: float = Field(default=3.0, gt=0)
    hold_min: int = Field(default=600, ge=5)
    session_from: int = Field(default=1000, ge=0, le=2359)   # HHMM server time
    session_to: int = Field(default=2000, ge=0, le=2359)
    max_day: int = Field(default=2, ge=1, le=20)
    day_end: int = Field(default=2255, ge=0, le=2359)        # HHMM server time: flat from here
    trade_dir: Literal["Long & Short", "Long only", "Short only"] = "Long & Short"


# ---------------------------------------------------------------- MT5 indicator equivalents
def ema(values: list[float], period: int) -> list[float]:
    """iMA MODE_EMA: seeded with the first value."""
    a = 2.0 / (period + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * a + out[-1] * (1 - a))
    return out


def rsi(closes: list[float], period: int = 14) -> list[float | None]:
    """iRSI: simple-average seed at index `period`, then Wilder smoothing."""
    out: list[float | None] = [None] * len(closes)
    if len(closes) <= period:
        return out
    pos = sum(max(closes[i] - closes[i - 1], 0) for i in range(1, period + 1)) / period
    neg = sum(max(closes[i - 1] - closes[i], 0) for i in range(1, period + 1)) / period

    def value(p, n):
        return 100.0 - 100.0 / (1.0 + p / n) if n != 0 else (100.0 if p != 0 else 50.0)

    out[period] = value(pos, neg)
    for i in range(period + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        pos = (pos * (period - 1) + max(d, 0)) / period
        neg = (neg * (period - 1) + max(-d, 0)) / period
        out[i] = value(pos, neg)
    return out


def true_range(bars: list[dict]) -> list[float]:
    tr = [bars[0]["high"] - bars[0]["low"]]
    for i in range(1, len(bars)):
        pc = bars[i - 1]["close"]
        tr.append(max(bars[i]["high"], pc) - min(bars[i]["low"], pc))
    return tr


def atr(bars: list[dict], period: int = 14) -> float | None:
    """iATR at the newest bar: simple average of the last `period` true ranges."""
    if len(bars) <= period:
        return None
    tr = true_range(bars)
    return sum(tr[-period:]) / period


def adx(bars: list[dict], period: int = 14) -> tuple[float, float, float]:
    """iADX (not Wilder): +DM/-DM as % of TR, each EMA-smoothed; ADX = EMA of the DX."""
    a = 2.0 / (period + 1)
    pdi = ndi = val = 0.0
    for i in range(1, len(bars)):
        up = bars[i]["high"] - bars[i - 1]["high"]
        dn = bars[i - 1]["low"] - bars[i]["low"]
        up, dn = max(up, 0.0), max(dn, 0.0)
        if up > dn:
            dn = 0.0
        elif up < dn:
            up = 0.0
        else:
            up = dn = 0.0
        pc = bars[i - 1]["close"]
        tr = max(abs(bars[i]["high"] - bars[i]["low"]), abs(bars[i]["high"] - pc), abs(bars[i]["low"] - pc))
        pd, nd = (100.0 * up / tr, 100.0 * dn / tr) if tr != 0 else (0.0, 0.0)
        pdi = pdi + (pd - pdi) * a
        ndi = ndi + (nd - ndi) * a
        s = pdi + ndi
        dx = 100.0 * abs((pdi - ndi) / s) if s != 0 else 0.0
        val = val + (dx - val) * a
    return val, pdi, ndi


# ---------------------------------------------------------------- strategy state
@dataclass(frozen=True)
class ConfluenceState:
    day: int                  # server-time day number of the newest closed candle
    close: float
    entry: str | None         # "LONG" / "SHORT" when every condition agrees
    stop_dist: float | None   # price distance from the close to the stop
    in_session: bool
    reason: str               # short description for the signal log


def _hhmm(minutes: int) -> int:
    return (minutes // 100) * 60 + minutes % 100


def closed_before(bars: list[dict], seconds: int, t: float) -> list[dict]:
    """Candles of another timeframe that had closed by time `t` (the tester's shift 1)."""
    return [b for b in bars if b["time"] + seconds <= t + 1e-6]


def confluence_state(bars: list[dict], mid: list[dict], high: list[dict], seconds: int, server_offset: int,
                     trades_today: int, cfg: ConfluenceSettings | None = None,
                     mid_seconds: int = 900, high_seconds: int = 3600) -> ConfluenceState | None:
    """Evaluate the newest CLOSED candle of `bars` (oldest first). `mid` / `high` are the M15 / H1
    candles (any recent history, forming ones are ignored). `trades_today` = entries already made
    today by this stream (server day)."""
    cfg = cfg or ConfluenceSettings()
    if len(bars) < 60:
        return None
    last = bars[-1]
    close_t = last["time"] + seconds                     # candle close = the tester's "current bar" time
    srv_open = last["time"] + server_offset
    day = int(srv_open // 86400)
    minute = int(((close_t + server_offset) % 86400) // 60)
    in_session = _hhmm(cfg.session_from) <= minute <= _hhmm(cfg.session_to)
    none = ConfluenceState(day, last["close"], None, None, in_session, "")
    if not in_session or trades_today >= cfg.max_day:
        return none

    mid_c = closed_before(mid, mid_seconds, close_t)
    high_c = closed_before(high, high_seconds, close_t)
    if len(mid_c) < 60 or (cfg.use_c1 and len(high_c) < 210):
        return none
    m_close = [b["close"] for b in mid_c]
    e20m, e50m = ema(m_close, 20)[-1], ema(m_close, 50)[-1]
    if cfg.use_c1:
        h_close = [b["close"] for b in high_c]
        e200, e50h, hc = ema(h_close, 200)[-1], ema(h_close, 50)[-1], h_close[-1]

    vol = [(b["high"] + b["low"] + b["close"]) / 3 for b in bars]
    pv = v = 0.0
    for b, tp in zip(bars, vol):
        if int((b["time"] + server_offset) // 86400) == day:
            w = max(float(b.get("volume", 1) or 1), 1.0)
            pv += tp * w
            v += w
    vwap = pv / v

    closes = [b["close"] for b in bars]
    r = rsi(closes, 14)
    if any(x is None for x in r[-7:]):
        return none
    r0, r1 = r[-1], r[-2]
    prior = r[-7:-1]                                     # the 6 candles before this one
    a = atr(bars, 14)
    adx_v, pdi, ndi = adx(bars, 14)
    if not a or a <= 0:
        return none
    o, c, prev = last["open"], last["close"], bars[-2]

    buy = ((not cfg.use_c1 or (hc > e200 and e50h > e200))
           and e20m > e50m and c > vwap and adx_v >= cfg.adx_min and pdi > ndi
           and min(prior) < cfg.rsi_dip and r1 <= 50 < r0
           and c > o and c > prev["high"])
    sell = ((not cfg.use_c1 or (hc < e200 and e50h < e200))
            and e20m < e50m and c < vwap and adx_v >= cfg.adx_min and ndi > pdi
            and max(prior) > 100 - cfg.rsi_dip and r1 >= 50 > r0
            and c < o and c < prev["low"])
    side = None
    if buy and cfg.trade_dir != "Short only":
        side = "LONG"
    elif sell and cfg.trade_dir != "Long only":
        side = "SHORT"
    if side is None:
        return none
    six = bars[-6:]
    if side == "LONG":
        dist = c - (min(b["low"] for b in six) - 0.1 * a)
    else:
        dist = (max(b["high"] for b in six) + 0.1 * a) - c
    dist = min(max(dist, 0.7 * a), 3.0 * a)
    what = (f"Confluence7 {'BUY' if side == 'LONG' else 'SELL'}: H1 trend, M15 EMA20/50, VWAP {vwap:.2f}, "
            f"ADX {adx_v:.0f}, RSI {r1:.0f}->{r0:.0f}")
    return ConfluenceState(day, c, side, dist, in_session, what)


def must_exit(entry_close: float, candle_close: float, server_offset: int, cfg: ConfluenceSettings) -> str | None:
    """Time exits for an open trade, checked at each candle close (target / stop sit at the broker)."""
    if candle_close - entry_close >= cfg.hold_min * 60 - 1e-6:
        return f"time exit after {cfg.hold_min} minutes"
    minute = int(((candle_close + server_offset) % 86400) // 60)
    if minute >= _hhmm(cfg.day_end):
        return "day end"
    return None
