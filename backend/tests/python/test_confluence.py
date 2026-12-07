import json
from pathlib import Path

import pytest

from app.signals.confluence import ConfluenceSettings, adx, atr, confluence_state, ema, must_exit, rsi
from app.signals.runner import SignalEngine
from app.signals.ut_engine import StreamConfig

M5 = 300
DATA = json.loads((Path(__file__).parent / "data" / "c7_xauusd_20251127.json").read_text())
SIGNAL = DATA["signal_open"]            # MT5 tester bought on this candle (server time)


def candles(rows, until=None, scale=1.0):
    """Fixture rows -> bot candles. `until`: keep candles that OPEN before this time."""
    return [dict(time=r[0], open=r[1] * scale, high=r[2] * scale, low=r[3] * scale, close=r[4] * scale, volume=r[5])
            for r in rows if until is None or r[0] < until]


def state_at(open_time, cfg=None, trades_today=0):
    close_t = open_time + M5
    bars = candles(DATA["M5"], close_t)[-603:]
    return confluence_state(bars, candles(DATA["M15"], close_t), candles(DATA["H1"], close_t), M5, 0,
                            trades_today, cfg)


# ------------------------------------------------------------------ MT5 indicator formulas
def test_ema_is_seeded_with_the_first_value():
    assert ema([10, 20], 3) == pytest.approx([10, 15])


def test_rsi_uses_a_simple_seed_then_wilder_smoothing():
    closes = [1, 2, 3, 2, 3]
    r = rsi(closes, 2)
    assert r[:2] == [None, None]
    assert r[2] == pytest.approx(100.0)                    # two rises, no fall
    # seed pos 1, neg 0 -> next: pos (1*1+0)/2 = 0.5, neg (0+1)/2 = 0.5 -> RSI 50
    assert r[3] == pytest.approx(50.0)
    assert rsi([5, 5, 5], 2)[2] == 50.0                     # no movement at all


def test_atr_is_a_simple_average_of_true_range():
    bars = [dict(high=11, low=9, close=10), dict(high=12, low=10, close=11), dict(high=15, low=11, close=14)]
    # true ranges: 2 (first bar), 2, max(15,11)-min(11,11) = 4
    assert atr(bars, 2) == pytest.approx(3.0)
    assert atr(bars[:2], 2) is None


def test_adx_points_the_way_of_a_steady_trend():
    up = [dict(high=10 + i + 0.5, low=10 + i - 0.5, close=10 + i) for i in range(60)]
    val, pdi, ndi = adx(up, 14)
    assert pdi > ndi and val > 50
    down = [dict(high=-b["low"], low=-b["high"], close=-b["close"]) for b in up]
    val2, pdi2, ndi2 = adx(down, 14)
    assert ndi2 > pdi2 and val2 == pytest.approx(val)


# ------------------------------------------------------------------ real MT5 candles
def test_bot_signals_the_same_candle_as_the_mt5_tester():
    st = state_at(SIGNAL)
    assert st is not None and st.entry == "LONG" and st.in_session
    candle = candles(DATA["M5"], SIGNAL + M5)[-1]
    assert st.close == candle["close"]
    lows = [b["low"] for b in candles(DATA["M5"], SIGNAL + M5)[-6:]]
    assert st.close - st.stop_dist <= min(lows)            # stop below the 6-candle swing
    # the candles just before and after do not signal
    assert state_at(SIGNAL - M5).entry is None
    assert state_at(SIGNAL + M5).entry is None


def test_filters_block_the_same_candle():
    assert state_at(SIGNAL, ConfluenceSettings(trade_dir="Short only")).entry is None
    assert state_at(SIGNAL, trades_today=2).entry is None                        # max 2 a day
    assert state_at(SIGNAL, ConfluenceSettings(session_from=1300)).entry is None  # outside the session
    assert state_at(SIGNAL, ConfluenceSettings(adx_min=99)).entry is None


def test_time_exits():
    cfg = ConfluenceSettings()
    entry = 20_000 * 86400 + 12 * 3600                                           # 12:00 server time
    assert must_exit(entry, entry + 3600, 0, cfg) is None
    assert "600 minutes" in must_exit(entry, entry + 600 * 60, 0, cfg)
    late = 20_000 * 86400 + 20 * 3600
    assert must_exit(late, 20_000 * 86400 + 22 * 3600 + 50 * 60, 0, cfg) is None
    assert must_exit(late, 20_000 * 86400 + 22 * 3600 + 55 * 60, 0, cfg) == "day end"


# ------------------------------------------------------------------ engine
SCALE = 1 / 3800   # gold ~4150 -> ~1.09, the fake broker's EURUSD price level (every condition is scale-free)


def stream():
    return StreamConfig(instance="c7_test", tv_symbol="OANDA:EURUSD", timeframe="5", strategy="confluence",
                        risk_percent=0.5, history_bars=600)


def poll(env, open_time):
    """Run the engine when the candle opening at `open_time` has just closed (bars as MT5 would give)."""
    now = open_time + M5 + 5
    env.now[0] = now
    for tf, key in ((M5, "5"), (900, "15"), (3600, "60")):
        rows = DATA["M5" if tf == M5 else "M15" if tf == 900 else "H1"]
        env.broker.bars[("EURUSD", key)] = candles(rows, now, SCALE)   # includes the forming candle
    last = env.broker.bars[("EURUSD", "5")][-2]["close"]
    env.broker.quotes["EURUSD"] = (round(last, 5), round(last, 5) + 0.00002)
    env.worker.maintain()
    SignalEngine(env.settings, env.db, env.broker, env.mapper, mode="trade", streams=[stream()]).poll(now)
    return env.db.status()["recent_events"]


def test_engine_enters_on_the_mt5_candle_and_closes_after_600_minutes(env):
    events = poll(env, SIGNAL)
    assert [(e["event_type"], e["status"]) for e in events] == [("entry", "QUEUED")]
    env.worker.tick()
    record = env.db.open_positions()[0]
    st = state_at(SIGNAL)
    assert record["side"] == "LONG"
    assert record["stop_distance"] == pytest.approx(st.stop_dist * SCALE, abs=3e-5)
    assert record["target_distance"] == pytest.approx(3 * st.stop_dist * SCALE, abs=3e-5)
    # the fake broker never hits stop/target: closed by the 600-minute time exit (entry 11:55 -> 21:55)
    t = SIGNAL + M5
    while True:
        top = poll(env, t)[0]
        if top["event_type"] == "date_end":
            break
        t += M5
        assert t < SIGNAL + 12 * 3600
    assert (t + M5) % 86400 == 21 * 3600 + 55 * 60
    env.worker.tick()
    assert env.db.open_positions() == []
