from dataclasses import replace

import pytest

from app import news


def run(env, **kwargs):
    row = env.enqueue(**kwargs)
    env.worker.tick()
    return env.db.event(row["id"])


def calendar(env, minutes_from_now, country="USD", impact="High", title="Non-Farm Employment Change"):
    event = {"title": title, "country": country, "impact": impact, "time": env.now[0] + minutes_from_now * 60,
             "forecast": "", "previous": ""}
    env.db.set_state("news_calendar", {"fetched_at": env.now[0], "error": None, "events": [event]})
    return event


def test_symbol_currencies():
    assert news.symbol_currencies("XAUUSD") == {"USD"}
    assert news.symbol_currencies("XAGUSD") == {"USD"}
    assert news.symbol_currencies("EURUSD") == {"EUR", "USD"}
    assert news.symbol_currencies("USDCNH") == {"USD", "CNY"}
    assert news.symbol_currencies("NVDA") == {"USD"}


def test_parse_calendar_converts_new_york_time_to_epoch():
    events = news.parse_calendar([
        {"title": "Non-Farm Employment Change", "country": "USD", "date": "2026-12-04T08:30:00-05:00",
         "impact": "High", "forecast": "50K", "previous": "40K"},
        {"title": "broken", "date": "not a date"},
    ])
    assert len(events) == 1
    assert events[0]["time"] == 1796391000  # 13:30 UTC = 19:00 IST


def test_parse_headlines_keeps_gold_and_silver_stories():
    xml = b"""<?xml version="1.0"?><rss><channel>
      <item><title>Gold jumps after NFP - Reuters</title><link>https://example.com/a</link>
        <pubDate>Fri, 04 Dec 2026 13:40:00 GMT</pubDate><source url="https://reuters.com">Reuters</source></item>
      <item><title>Oil slips - Reuters</title><link>https://example.com/b</link>
        <pubDate>Fri, 04 Dec 2026 13:41:00 GMT</pubDate><source url="https://reuters.com">Reuters</source></item>
      <item><title>Silver and gold rally - Kitco</title><link>javascript:alert(1)</link>
        <pubDate>Fri, 04 Dec 2026 14:00:00 GMT</pubDate><source url="https://kitco.com">Kitco</source></item>
    </channel></rss>"""
    items = news.parse_headlines(xml)
    assert [i["title"] for i in items] == ["Silver and gold rally", "Gold jumps after NFP"]
    assert items[0]["tags"] == ["gold", "silver"] and items[0]["link"] == ""  # unsafe link dropped
    assert items[1]["source"] == "Reuters"


def test_validate_settings_rejects_bad_values():
    with pytest.raises(ValueError):
        news.validate_settings({"protect_mode": "panic"})
    with pytest.raises(ValueError):
        news.validate_settings({"impacts": []})
    with pytest.raises(ValueError):
        news.validate_settings({"block_before_min": 999})
    assert news.validate_settings({"impacts": ["Medium", "High"]})["impacts"] == ["High", "Medium"]


def test_entry_blocked_before_high_impact_news(env):
    calendar(env, 10)
    row = run(env)
    assert row["status"] == "REJECTED"
    assert row["error"].startswith("news_blackout: USD Non-Farm")
    assert not env.broker.live and not env.broker.sent
    assert env.db.audit_rows(5, ["news_entry_blocked"])


def test_entry_blocked_after_release_until_window_ends(env):
    calendar(env, -20)
    assert run(env)["status"] == "REJECTED"
    calendar(env, -31)
    assert run(env, trade_id="trade-2")["status"] == "EXECUTED"


def test_other_currency_medium_impact_and_disabled_filter_do_not_block(env):
    calendar(env, 5, country="JPY")
    assert run(env)["status"] == "EXECUTED"
    env.broker.live.clear()
    env.db.close_position("main", "trade-1", env.now[0])
    calendar(env, 5, impact="Medium")
    assert run(env, trade_id="trade-2")["status"] == "EXECUTED"
    env.broker.live.clear()
    env.db.close_position("main", "trade-2", env.now[0])
    calendar(env, 5)
    env.db.set_state("news_settings", {**news.DEFAULTS, "enabled": False})
    assert run(env, trade_id="trade-3")["status"] == "EXECUTED"


def test_guard_closes_profitable_trade_before_news(env):
    assert run(env)["status"] == "EXECUTED"
    env.broker.live[0] = replace(env.broker.live[0], profit=12.5)
    calendar(env, 10)
    env.worker.tick()  # queues the close request
    env.worker.tick()  # executes it
    assert not env.db.open_positions()
    assert env.db.audit_rows(5, ["news_protect_close"])[0]["details"]["profit"] == 12.5


def test_guard_keeps_losing_trade_in_profit_mode_and_closes_it_once_positive(env):
    assert run(env)["status"] == "EXECUTED"
    env.broker.live[0] = replace(env.broker.live[0], profit=-4.0)
    calendar(env, 10)
    env.worker.tick()
    env.worker.tick()
    assert env.db.open_positions()
    assert len(env.db.audit_rows(5, ["news_protect_kept"])) == 1
    env.broker.live[0] = replace(env.broker.live[0], profit=1.0)
    env.worker.tick()
    env.worker.tick()
    assert not env.db.open_positions()


def test_guard_mode_all_closes_losing_trade(env):
    assert run(env)["status"] == "EXECUTED"
    env.broker.live[0] = replace(env.broker.live[0], profit=-4.0)
    env.db.set_state("news_settings", {**news.DEFAULTS, "protect_mode": "all"})
    calendar(env, 10)
    env.worker.tick()
    env.worker.tick()
    assert not env.db.open_positions()


def test_guard_does_nothing_outside_window_or_after_release(env):
    assert run(env)["status"] == "EXECUTED"
    env.broker.live[0] = replace(env.broker.live[0], profit=12.5)
    calendar(env, 40)  # protection starts 15 min before
    env.worker.tick()
    env.worker.tick()
    assert env.db.open_positions()
    calendar(env, -1)  # already released: too late, the stop handles it
    env.worker.tick()
    env.worker.tick()
    assert env.db.open_positions()
