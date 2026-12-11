"""Breakeven: move the stop to the entry price at +X R (ab_xauusd breakout_r)."""
from types import SimpleNamespace

import pytest

from app.signals.asianbreak import BreakoutSettings


def run(env, **kwargs):
    row = env.enqueue(**kwargs)
    env.worker.tick()
    return env.db.event(row["id"])


def use_breakeven(env, r=1.0):  # test trades carry a 1.5R target
    stream = SimpleNamespace(strategy="breakout", instance="main", tv_symbol="OANDA:EURUSD",
                             breakout=BreakoutSettings(breakeven_r=r))
    env.worker.engine = SimpleNamespace(streams=[stream], poll=lambda now: None)


def move_price(env, record, r):
    sign = 1 if record["side"] == "LONG" else -1
    mid = record["entry_price"] + sign * r * record["stop_distance"]
    env.broker.quotes["EURUSD"] = (round(mid - 0.00001, 5), round(mid + 0.00001, 5))


@pytest.mark.parametrize("side", ["LONG", "SHORT"])
def test_stop_moves_to_entry_at_trigger(env, side):
    use_breakeven(env)
    assert run(env, side=side)["status"] == "EXECUTED"
    record = env.db.open_positions()[0]
    sent = len(env.broker.sent)
    move_price(env, record, 0.8)
    env.worker.maintain()
    assert len(env.broker.sent) == sent  # not yet
    move_price(env, record, 1.2)
    env.worker.maintain()
    pos = env.broker.live[0]
    assert abs(pos.sl - pos.price_open) < 1e-9
    assert env.broker.sent[-1]["action"] == 6
    assert abs(env.db.open_positions()[0]["sl"] - pos.price_open) < 1e-9
    # Later cycles: no further sends, no hold, reconciler accepts the new stop.
    move_price(env, record, 0.3)
    env.worker.maintain()
    env.worker.maintain()
    assert len(env.broker.sent) == sent + 1
    assert not env.db.get_state("safety_hold")
    assert env.worker.reconciled


def test_rejected_move_keeps_trading_and_retries(env):
    use_breakeven(env)
    assert run(env)["status"] == "EXECUTED"
    record = env.db.open_positions()[0]
    original_sl = env.broker.live[0].sl
    move_price(env, record, 1.2)
    env.broker.next_behaviors = ["reject"]
    env.worker.maintain()
    assert env.broker.live[0].sl == original_sl
    assert not env.db.get_state("safety_hold")
    assert env.worker.reconciled
    env.worker.maintain()  # waits before the next try
    assert env.broker.live[0].sl == original_sl
    env.now[0] += 16
    env.worker.maintain()
    pos = env.broker.live[0]
    assert abs(pos.sl - pos.price_open) < 1e-9
    assert env.db.operation(f"{record['event_pk']}:BREAKEVEN2")["status"] == "CONFIRMED"
    assert not env.db.get_state("safety_hold")


def test_streams_without_breakeven_are_untouched(env):
    use_breakeven(env, r=0)
    assert run(env)["status"] == "EXECUTED"
    record = env.db.open_positions()[0]
    sent = len(env.broker.sent)
    move_price(env, record, 1.4)
    env.worker.maintain()
    assert len(env.broker.sent) == sent


def test_trigger_is_remembered_after_price_pulls_back(env):
    use_breakeven(env)
    assert run(env)["status"] == "EXECUTED"
    record = env.db.open_positions()[0]
    move_price(env, record, 1.1)
    env.broker.next_behaviors = ["reject"]
    env.worker.maintain()  # triggered, first try rejected
    move_price(env, record, 0.5)  # price pulls back, still above the entry
    env.now[0] += 16
    env.worker.maintain()
    pos = env.broker.live[0]
    assert abs(pos.sl - pos.price_open) < 1e-9


def test_restart_after_unsaved_move_adopts_new_stop(env):
    use_breakeven(env)
    assert run(env)["status"] == "EXECUTED"
    before = env.db.open_positions()[0]
    move_price(env, before, 1.2)
    env.worker.maintain()
    # Simulate a crash after MT5 confirmed the move but before the journal kept the new stop.
    env.db.save_position({**env.db.open_positions()[0], "sl": before["sl"]})
    env.worker.maintain()
    assert not env.db.get_state("safety_hold")
    assert env.worker.reconciled
    assert abs(env.db.open_positions()[0]["sl"] - env.broker.live[0].price_open) < 1e-9
