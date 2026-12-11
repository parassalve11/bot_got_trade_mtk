import math
from datetime import date

import pytest

from app.signals.daily import DailySettings, daily_exit, daily_state
from app.signals.runner import SignalEngine
from app.signals.ut_engine import StreamConfig

DAY, H1 = 86400, 3600


def day_no(d: date) -> int:
    return d.toordinal() - date(1970, 1, 1).toordinal()


def flat_days(last_day: int, n=30, lo=1.0990, hi=1.1010):
    """`n` completed daily candles ending the day before `last_day`, plus `last_day` itself (forming)."""
    days = [dict(time=(last_day - n + k) * DAY, open=1.1, high=hi, low=lo, close=1.1) for k in range(n + 1)]
    return days


def hours(today: int, upto=1):
    """Yesterday's 22:00 candle, then today's candles from 00:00 through `upto` - 1."""
    out = [dict(time=(today - 1) * DAY + 22 * H1, open=1.1, high=1.1, low=1.1, close=1.1)]
    out += [dict(time=today * DAY + k * H1, open=1.1, high=1.1, low=1.1, close=1.1002) for k in range(upto)]
    return out


FRIDAY = day_no(date(2026, 12, 11))


def test_friday_buy_only_on_the_first_candle_of_a_friday():
    cfg = DailySettings(mode="friday", stop_atr=1.5)
    st = daily_state(hours(FRIDAY), flat_days(FRIDAY), 0, cfg)
    assert st.new_day and st.entry == "LONG"
    assert st.stop_dist == pytest.approx(1.5 * 0.002)                 # every completed day ranges 0.0020
    assert daily_state(hours(FRIDAY, upto=2), flat_days(FRIDAY), 0, cfg).entry is None   # second candle
    thursday = FRIDAY - 1
    assert daily_state(hours(thursday), flat_days(thursday), 0, cfg).entry is None


def test_friday_trade_closes_at_the_start_of_the_next_trading_day():
    cfg = DailySettings(mode="friday", hold_days=1)
    entry_hour = FRIDAY * DAY
    days = flat_days(FRIDAY)
    assert daily_exit(hours(FRIDAY, upto=20), days, entry_hour, cfg) is None   # still Friday
    monday = FRIDAY + 3
    days = days + [dict(time=monday * DAY, open=1.1, high=1.1, low=1.1, close=1.1)]
    assert daily_exit(hours(monday), days, entry_hour, cfg) == "held 1 trading day"


def test_weekday_comes_from_server_time():
    cfg = DailySettings(mode="friday")
    shift = 7200   # bot times = server time - 2 h, so midnight Friday server time looks like Thursday 22:00
    h = [dict(b, time=b["time"] - shift) for b in hours(FRIDAY)]
    d = [dict(b, time=b["time"] - shift) for b in flat_days(FRIDAY)]
    assert daily_state(h, d, shift, cfg).entry == "LONG"
    assert daily_state(h, d, 0, cfg).entry is None


@pytest.mark.parametrize("day,expected", [
    (date(2026, 7, 31), "LONG"),    # Friday, last weekday of July
    (date(2026, 7, 30), None),
    (date(2026, 10, 30), "LONG"),   # Friday; 31 Oct is a Saturday
    (date(2026, 11, 30), "LONG"),   # Monday, last day of November
    (date(2026, 11, 27), None),
])
def test_turn_of_month_buys_on_the_last_trading_day(day, expected):
    cfg = DailySettings(mode="turn_of_month", stop_atr=2.0, hold_days=5)
    n = day_no(day)
    assert daily_state(hours(n), flat_days(n), 0, cfg).entry == expected


def test_turn_of_month_holds_five_trading_days():
    cfg = DailySettings(mode="turn_of_month", hold_days=5)
    start = day_no(date(2026, 11, 30))
    days = flat_days(start)
    for k in range(1, 5):
        days.append(dict(time=(start + k) * DAY, open=1.1, high=1.1, low=1.1, close=1.1))
        assert daily_exit(hours(start + k), days, start * DAY, cfg) is None
    days.append(dict(time=(start + 5) * DAY, open=1.1, high=1.1, low=1.1, close=1.1))
    assert daily_exit(hours(start + 5), days, start * DAY, cfg) == "held 5 trading days"


def breakout_days(today: int):
    days = flat_days(today)
    days[-2] = dict(days[-2], high=1.1022, low=1.0998, close=1.1020)   # yesterday closes above the 20-day high
    return days


def test_breakout_buys_a_new_20_day_high_and_exits_below_the_10_day_low():
    cfg = DailySettings(mode="breakout", stop_atr=2.0, entry_len=20, exit_len=10)
    today = FRIDAY
    st = daily_state(hours(today), breakout_days(today), 0, cfg)
    assert st.entry == "LONG" and "20-day high" in st.reason
    flat = flat_days(today)
    assert daily_state(hours(today), flat, 0, cfg).entry is None
    # The next day it is not new again (the close before was already above the high).
    nxt = breakout_days(today) + [dict(time=(today + 1) * DAY, open=1.1, high=1.1, low=1.1, close=1.1)]
    nxt[-2] = dict(nxt[-2], high=1.1030, close=1.1025)
    assert daily_state(hours(today + 1), nxt, 0, cfg).entry is None
    assert daily_exit(hours(today + 1), nxt, today * DAY, cfg) is None
    nxt[-2] = dict(nxt[-2], low=1.0980, close=1.0985)                    # closes below the 10-day low
    assert daily_exit(hours(today + 1), nxt, today * DAY, cfg).startswith("daily close below the 10-day low")


def test_daily_stream_is_swing_group():
    assert StreamConfig(tv_symbol="OANDA:EURUSD", timeframe="60", strategy="daily").group == "swing"


def stream():
    return StreamConfig(instance="dc_eurusd", tv_symbol="OANDA:EURUSD", timeframe="60", strategy="daily",
                        risk_percent=0.5, history_bars=200, daily=dict(mode="breakout", stop_atr=2.0))


def run(env, h, d):
    env.broker.bars[("EURUSD", "60")] = h + [dict(h[-1], time=h[-1]["time"] + H1)]
    env.broker.bars[("EURUSD", "1440")] = d
    env.now[0] = h[-1]["time"] + H1 + 5
    env.worker.maintain()
    SignalEngine(env.settings, env.db, env.broker, env.mapper, mode="trade", streams=[stream()]).poll(env.clock())
    return env.db.status()["recent_events"]


def test_engine_opens_and_closes_a_daily_breakout(env):
    today = math.floor(env.now[0] / DAY)
    events = run(env, hours(today), breakout_days(today))
    assert [(e["event_type"], e["status"]) for e in events] == [("entry", "QUEUED")]
    env.worker.tick()
    record = env.db.open_positions()[0]
    assert record["instance"] == "dc_eurusd" and record["side"] == "LONG" and record["target_distance"] is None
    tr = [0.002] * 29 + [0.0024]
    atr = sum(tr[:14]) / 14
    for x in tr[14:]:
        atr = (atr * 13 + x) / 14
    assert record["stop_distance"] == pytest.approx(2 * atr, abs=2e-5)

    nxt = breakout_days(today) + [dict(time=(today + 1) * DAY, open=1.1, high=1.1, low=1.1, close=1.1)]
    nxt[-2] = dict(nxt[-2], low=1.0980, close=1.0985)
    events = run(env, hours(today + 1), nxt)
    assert events[0]["event_type"] == "date_end"
    env.worker.tick()
    assert env.db.open_positions() == [] and env.broker.live == []
