import math

import pytest

from app.signals.fibpivot import FibPivotSettings, fib_levels, fibpivot_state
from app.signals.runner import SignalEngine
from app.signals.ut_engine import StreamConfig

M15 = 900
# Previous day: high 1.1020, low 1.0980, close 1.1000 -> P 1.1000, range 0.0040
P, R1, R2, R3 = 1.1000, 1.1000 + 0.382 * 0.004, 1.1000 + 0.618 * 0.004, 1.1040
S1, S2, S3 = 1.1000 - 0.382 * 0.004, 1.1000 - 0.618 * 0.004, 1.0960


def two_days(day0, closes_today):
    """96 M15 candles of the previous day (H 1.1020 / L 1.0980 / C 1.1000), then today's closes from 00:00."""
    bars, t = [], day0 - 86400
    for k in range(96):
        bars.append(dict(time=t, open=1.1000, high=1.1020 if k == 10 else 1.1001,
                         low=1.0980 if k == 20 else 1.0999, close=1.1000))
        t += M15
    for c in closes_today:
        bars.append(dict(time=t, open=c, high=c + 0.0001, low=c - 0.0001, close=c))
        t += M15
    return bars


def test_levels():
    lv = fib_levels(1.1020, 1.0980, 1.1000)
    assert (lv.pivot, lv.r1, lv.r2, lv.r3) == pytest.approx((P, R1, R2, R3))
    assert (lv.s1, lv.s2, lv.s3) == pytest.approx((S1, S2, S3))


def test_first_close_above_r1_is_a_buy_with_stop_at_pivot():
    day0 = 20_000 * 86400
    bars = two_days(day0, [1.1000, 1.1018])
    st = fibpivot_state(bars, M15, 0)
    assert st.entry == "LONG" and st.stop == pytest.approx(P) and st.target == pytest.approx(R2)
    assert fibpivot_state(bars, M15, 0, FibPivotSettings(target="t2")).target == pytest.approx(R3)
    assert fibpivot_state(bars[:-1], M15, 0).entry is None
    assert fibpivot_state(bars, M15, 0, FibPivotSettings(trade_dir="Short only")).entry is None


def test_sell_below_s1():
    day0 = 20_000 * 86400
    st = fibpivot_state(two_days(day0, [1.1000, 1.0982]), M15, 0)
    assert st.entry == "SHORT" and st.target == pytest.approx(S2)


def test_only_the_first_trigger_of_the_day_counts():
    day0 = 20_000 * 86400
    assert fibpivot_state(two_days(day0, [1.1018, 1.1000, 1.0982]), M15, 0).entry is None   # up first, later down
    assert fibpivot_state(two_days(day0, [1.1018, 1.1000, 1.1018]), M15, 0).entry is None   # second cross up


def test_filtered_trigger_does_not_use_up_the_day():
    day0 = 20_000 * 86400
    bars = two_days(day0, [1.1018, 1.1000, 1.0982])           # up (filtered), then down
    assert fibpivot_state(bars, M15, 0, FibPivotSettings(trade_dir="Short only")).entry == "SHORT"


def test_no_previous_day_no_levels():
    day0 = 20_000 * 86400
    today = two_days(day0, [1.1000, 1.1018])[96:]
    assert fibpivot_state(today, M15, 0).levels is None


def test_no_entry_after_entry_until():
    day0 = 20_000 * 86400
    bars = two_days(day0, [1.1000] * 80 + [1.1018])          # trigger candle opens at 20:00
    assert fibpivot_state(bars, M15, 0).entry is None


def stream(target="t1"):
    return StreamConfig(instance=f"fp_{target}", tv_symbol="OANDA:EURUSD", timeframe="15", strategy="fibpivot",
                        risk_percent=0.5, history_bars=300, fibpivot=dict(target=target))


def run(env, bars, cfg):
    forming = bars[-1]["time"] + M15
    env.now[0] = forming + 5
    env.broker.bars["EURUSD"] = bars + [dict(bars[-1], time=forming)]
    env.worker.maintain()
    SignalEngine(env.settings, env.db, env.broker, env.mapper, mode="trade", streams=[cfg]).poll(env.clock())
    return env.db.status()["recent_events"]


@pytest.mark.parametrize("target,distance", [("t1", R2 - 1.1018), ("t2", R3 - 1.1018)])
def test_engine_trades_levels_and_closes_at_day_end(env, target, distance):
    day0 = math.floor(env.now[0] / 86400) * 86400
    bars = two_days(day0, [1.1000, 1.1018])
    events = run(env, bars, stream(target))
    assert [(e["event_type"], e["status"]) for e in events] == [("entry", "QUEUED")]
    env.worker.tick()
    record = env.db.open_positions()[0]
    assert record["side"] == "LONG"
    assert record["stop_distance"] == pytest.approx(1.1018 - P, abs=2e-5)
    assert record["target_distance"] == pytest.approx(distance, abs=2e-5)

    rest = two_days(day0, [1.1000, 1.1018] + [1.1019] * 90)[len(bars):]   # .. 22:30 candle closes 22:45
    for k in range(len(rest)):
        top = run(env, bars + rest[:k + 1], stream(target))[0]["event_type"]
        if top == "date_end":
            break
    assert rest[k]["time"] % 86400 == 22 * 3600 + 30 * 60    # the candle that ends 22:45 server time
    env.worker.tick()
    assert env.db.open_positions() == [] and env.broker.live == []


def test_engine_skips_when_price_is_already_past_the_target(env):
    day0 = math.floor(env.now[0] / 86400) * 86400
    bars = two_days(day0, [1.1000, 1.1030])                   # closes above R2 on the trigger candle
    assert run(env, bars, stream("t1")) == []
