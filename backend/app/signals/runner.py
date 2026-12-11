"""Built-in signal source: MT5 candles -> UT Bot -> the same durable queue as webhooks.

Runs inside the worker (the only process allowed to use MT5). Every signal becomes a
normal AlertEnvelope, so all executor risk checks, deduplication and recovery apply.
Event IDs are derived from the candle time, so re-evaluating a candle after a restart
can never create a second order.
"""

import logging
import math
from datetime import datetime, timezone

from app.control import effective_stream_mode
from app.schemas import ENTRY_EVENTS, AlertEnvelope
from app.signals.asianbreak import breakout_state
from app.signals.confluence import confluence_state, must_exit
from app.signals.daily import daily_exit, daily_state
from app.signals.fibpivot import fibpivot_state
from app.signals.meanrev import meanrev_state
from app.signals.patterns import pattern_signals
from app.signals.ut_engine import (BarSignal, decide, htf_direction_at, htf_series, load_streams,
                                   signal_series)
from app.trading.errors import Reject, Retryable

log = logging.getLogger(__name__)
# Never act on a candle that closed long ago (e.g. worker restarted late): stay flat.
MAX_CANDLE_LAG_SECONDS = 120


class SignalEngine:
    def __init__(self, settings, db, broker, symbols, *, mode=None, streams=None):
        self.settings, self.db, self.broker, self.symbols = settings, db, broker, symbols
        self.mode = mode or settings.engine_mode  # "watch" logs only, "trade" enqueues orders
        all_streams = streams if streams is not None else load_streams(settings.engine_config_path)
        self.streams = list(all_streams)  # disabled streams can be switched on from the dashboard
        self.last_error = {}

    def _guard(self, stream, fn):
        key = (stream.instance, stream.tv_symbol)
        try:
            result = fn()
            self.last_error.pop(key, None)
            return result
        except (Retryable, Reject) as exc:
            if self.last_error.get(key) != str(exc):  # Log changes, not every poll.
                log.warning("engine_poll_failed", extra={"reason": str(exc), "event_id": stream.tv_symbol})
                self.last_error[key] = str(exc)
        except Exception:
            # A signal bug must never stop the worker that manages open positions.
            if self.last_error.get(key) != "unexpected":
                log.exception("engine_unexpected_failure", extra={"event_id": stream.tv_symbol})
                self.last_error[key] = "unexpected"
        return None

    def poll(self, now: float):
        """Evaluate every stream first, then queue closes before entries.

        Several streams can share a symbol (split targets). Queuing all closes for a candle before
        any new entry avoids briefly holding opposite positions on the same symbol.
        """
        pending = []
        for stream in self.streams:
            mode = effective_stream_mode(self.db, stream, self.mode)
            if mode == "off":
                continue
            item = self._guard(stream, lambda s=stream, m=mode: self.poll_stream(s, now, watch_only=m != "trade"))
            if item:
                pending.append((stream, item))
        pending.sort(key=lambda p: 0 if p[1]["alert"].context.event not in ENTRY_EVENTS else 1)
        for stream, item in pending:
            def emit(item=item):
                self.emit(item["alert"], item["rule"], now, watch_only=item["watch_only"], extra=item.get("extra"))
                self.db.set_state(item["key"], item["candle"])
            self._guard(stream, emit)

    def state_key(self, stream):
        return f"engine:{stream.instance}:{stream.tv_symbol}:{stream.timeframe}"

    def poll_stream(self, stream, now: float, *, watch_only: bool | None = None):
        """Evaluate the newest closed candle. Returns a pending alert to emit, or None."""
        watch_only = stream.watch_only if watch_only is None else watch_only
        rule = self.symbols.resolve(stream.tv_symbol, require_enabled=False)
        recent = self.broker.rates(rule.broker_symbol, stream.timeframe, 3)
        closed = [bar for bar in recent if bar["time"] + stream.seconds <= now]
        if not closed:
            return
        last = closed[-1]
        key = self.state_key(stream)
        if self.db.get_state(key) == last["time"]:
            return  # Already evaluated this candle.
        close_time = last["time"] + stream.seconds
        if now - close_time > MAX_CANDLE_LAG_SECONDS:
            self.db.set_state(key, last["time"])
            return
        if self.db.pending_events(rule.broker_symbol):
            return  # Let queued work finish so the position state below is current.
        bars = self.broker.rates(rule.broker_symbol, stream.timeframe, stream.history_bars + 3)
        bars = [b for b in bars if b["time"] <= last["time"]]
        if not bars or bars[-1]["time"] != last["time"]:
            raise Retryable("engine_history_not_aligned")
        symbol = self.broker.symbol(rule.broker_symbol)
        if stream.strategy == "patterns":
            return self.poll_patterns(stream, bars, rule, symbol, key, last["time"], close_time, now, watch_only)
        if stream.strategy == "meanrev":
            return self.poll_meanrev(stream, bars, rule, symbol, key, last["time"], close_time, now, watch_only)
        if stream.strategy == "breakout":
            return self.poll_breakout(stream, bars, rule, symbol, key, last["time"], close_time, now, watch_only)
        if stream.strategy == "fibpivot":
            return self.poll_fibpivot(stream, bars, rule, symbol, key, last["time"], close_time, now, watch_only)
        if stream.strategy == "daily":
            return self.poll_daily(stream, bars, rule, symbol, key, last["time"], close_time, now, watch_only)
        if stream.strategy == "confluence":
            return self.poll_confluence(stream, bars, rule, symbol, key, last["time"], close_time, now, watch_only)
        signal = signal_series(bars, stream, symbol.tick_size)[-1]
        position = self.journal_position(stream)
        trend = None
        if signal is not None and stream.htf_filter != "none":
            htf = [b for b in self.broker.rates(rule.broker_symbol, stream.htf_filter, 500) if b["time"] + 14400 <= now]
            if not htf:
                raise Retryable("engine_htf_history_unavailable")
            trend = htf_direction_at(htf_series(htf, stream), close_time)
        action = decide(signal, position["side"] if position else None, stream, trend)
        if action:
            alert = self.build_alert(stream, action, signal, position, close_time, symbol.tick_size, now)
            # Candle is marked as evaluated only after the alert is queued (see poll()).
            return {"alert": alert, "rule": rule, "watch_only": watch_only, "key": key, "candle": last["time"]}
        self.db.set_state(key, last["time"])
        return None

    def poll_patterns(self, stream, bars, rule, symbol, key, candle, close_time, now, watch_only):
        """Classic Chart Patterns: the chart's BUY/SELL on this candle, plus its 150-bar time exit."""
        cfg = stream.patterns
        found = pattern_signals(bars, cfg)[-1]
        position = self.journal_position(stream)
        action = None
        if position:
            entry_close = int(position["trade_id"].rsplit(":", 2)[-2]) / 1000
            held = sum(1 for b in bars if b["time"] + stream.seconds > entry_close + 1e-6)
            opposite = found is not None and found.side != position["side"]
            if opposite and cfg.rev_on_opp:
                action = "reverse"
            elif held >= cfg.max_hold:
                action = "time_exit"
        elif found is not None:
            action = "entry"
        if not action:
            self.db.set_state(key, candle)
            return None
        signal = BarSignal(position["side"], bars[-1]["close"], 1.0, None) if action == "time_exit" else None
        if found is not None and action != "time_exit":
            tick = symbol.tick_size
            loss = max(1.0, float(math.ceil(abs(found.close - found.stop) / tick - 1e-9)))
            profit = max(1.0, float(math.ceil(abs(found.target - found.close) / tick - 1e-9)))
            signal = BarSignal(found.side, found.close, loss, profit)
        alert = self.build_alert(stream, action, signal, position, close_time, symbol.tick_size, now)
        extra = {"reason": f"time exit after {cfg.max_hold} bars"} if action == "time_exit" else {
            "pattern": found.pattern, "stop": found.stop, "target": found.target}
        return {"alert": alert, "rule": rule, "watch_only": watch_only, "key": key, "candle": candle, "extra": extra}

    def poll_meanrev(self, stream, bars, rule, symbol, key, candle, close_time, now, watch_only):
        """RSI(2) mean reversion: entry with an ATR stop; close on the SMA5 cross or after max_hold candles."""
        cfg = stream.meanrev
        state = meanrev_state(bars, cfg)
        if state is None:
            raise Retryable("engine_history_too_short")
        position = self.journal_position(stream)
        action, extra, signal = None, None, None
        if position:
            entry_close = int(position["trade_id"].rsplit(":", 2)[-2]) / 1000
            held = sum(1 for b in bars if b["time"] + stream.seconds > entry_close + 1e-6)
            if state.exit_for(position["side"]):
                action, extra = "time_exit", {"reason": "close back across SMA%d" % cfg.exit_len}
            elif held >= cfg.max_hold:
                action, extra = "time_exit", {"reason": f"time exit after {cfg.max_hold} candles"}
            if action:
                signal = BarSignal(position["side"], state.close, 1.0, None)
        elif state.entry:
            action = "entry"
            stop = state.stop_for(state.entry, cfg.stop_atr)
            loss = max(1.0, float(math.ceil(abs(state.close - stop) / symbol.tick_size - 1e-9)))
            signal = BarSignal(state.entry, state.close, loss, None)
            extra = {"pattern": f"RSI(2) {state.rsi:.1f}", "stop": stop, "target": None}
        if not action:
            self.db.set_state(key, candle)
            return None
        alert = self.build_alert(stream, action, signal, position, close_time, symbol.tick_size, now)
        return {"alert": alert, "rule": rule, "watch_only": watch_only, "key": key, "candle": candle, "extra": extra}

    def poll_breakout(self, stream, bars, rule, symbol, key, candle, close_time, now, watch_only):
        """Asian-range breakout: first close beyond the range enters; flat before the day ends."""
        cfg = stream.breakout
        offset = self.settings.mt5_server_utc_offset_seconds
        state = breakout_state(bars, stream.seconds, offset, cfg)
        signal_state = state
        if cfg.leader:  # gold-led: the leader's breakout on the SAME candle gives the direction
            lead_rule = self.symbols.resolve(cfg.leader, require_enabled=False)
            lead = [b for b in self.broker.rates(lead_rule.broker_symbol, stream.timeframe, stream.history_bars + 3)
                    if b["time"] <= candle]
            if not lead or lead[-1]["time"] != candle:
                raise Retryable("engine_leader_history_not_aligned")
            signal_state = breakout_state(lead, stream.seconds, offset, cfg)
        position = self.journal_position(stream)
        action, extra, signal = None, None, None
        if position:
            entry_close = int(position["trade_id"].rsplit(":", 2)[-2]) / 1000
            entry_day = int((entry_close - stream.seconds + offset) // 86400)
            if state.exit_now or state.day != entry_day:
                action, extra = "time_exit", {"reason": "day end"}
                signal = BarSignal(position["side"], state.close, 1.0, None)
        elif signal_state.entry and (state.high is not None or not cfg.leader):
            action = "entry"
            side = signal_state.entry
            tick = symbol.tick_size
            if cfg.leader:
                half = (state.high - state.low) / 2
                mid = (state.high + state.low) / 2
                dist = cfg.stop_range_mult * half if cfg.stop_range_mult else abs(state.close - mid)
                what = (f"{cfg.leader.split(':')[-1]} broke its Asian range "
                        f"{signal_state.low:.2f}-{signal_state.high:.2f}")
            else:
                dist = abs(state.close - state.stop)
                what = f"Asian range {state.low:.2f}-{state.high:.2f} breakout"
            if dist <= 0:
                self.db.set_state(key, candle)
                return None
            loss = max(1.0, float(math.ceil(dist / tick - 1e-9)))
            profit = max(1.0, float(math.ceil(cfg.target_r * dist / tick - 1e-9))) if cfg.target_r else None
            signal = BarSignal(side, state.close, loss, profit)
            stop = state.close - dist if side == "LONG" else state.close + dist
            extra = {"pattern": what, "stop": stop, "target": None}
        if not action:
            self.db.set_state(key, candle)
            return None
        alert = self.build_alert(stream, action, signal, position, close_time, symbol.tick_size, now)
        return {"alert": alert, "rule": rule, "watch_only": watch_only, "key": key, "candle": candle, "extra": extra}

    def poll_fibpivot(self, stream, bars, rule, symbol, key, candle, close_time, now, watch_only):
        """Fibonacci pivot levels: first close across R1 / S1 enters (stop P, target T1 or T2); flat at day end."""
        cfg = stream.fibpivot
        offset = self.settings.mt5_server_utc_offset_seconds
        state = fibpivot_state(bars, stream.seconds, offset, cfg)
        position = self.journal_position(stream)
        action, extra, signal = None, None, None
        if position:
            entry_close = int(position["trade_id"].rsplit(":", 2)[-2]) / 1000
            entry_day = int((entry_close - stream.seconds + offset) // 86400)
            if state.exit_now or state.day != entry_day:
                action, extra = "time_exit", {"reason": "day end"}
                signal = BarSignal(position["side"], state.close, 1.0, None)
        elif state.entry:
            sign = 1 if state.entry == "LONG" else -1
            dist, reward = sign * (state.close - state.stop), sign * (state.target - state.close)
            if dist <= 0 or reward <= 0:  # price already past the target: skip, as the research did
                self.db.set_state(key, candle)
                return None
            tick = symbol.tick_size
            action = "entry"
            signal = BarSignal(state.entry, state.close, max(1.0, float(math.ceil(dist / tick - 1e-9))),
                               max(1.0, float(math.ceil(reward / tick - 1e-9))))
            lv = state.levels
            what = (f"Fib pivot {'BUY above R1' if sign == 1 else 'SELL below S1'} "
                    f"{lv.r1 if sign == 1 else lv.s1:.2f} (P {lv.pivot:.2f}, {cfg.target.upper()})")
            extra = {"pattern": what, "stop": state.stop, "target": state.target}
        if not action:
            self.db.set_state(key, candle)
            return None
        alert = self.build_alert(stream, action, signal, position, close_time, symbol.tick_size, now)
        return {"alert": alert, "rule": rule, "watch_only": watch_only, "key": key, "candle": candle, "extra": extra}

    def poll_confluence(self, stream, bars, rule, symbol, key, candle, close_time, now, watch_only):
        """Confluence7: all conditions agree -> entry with a swing stop and a fixed R target; time exits."""
        cfg = stream.confluence
        offset = self.settings.mt5_server_utc_offset_seconds
        position = self.journal_position(stream)
        action, extra, signal = None, None, None
        if position:
            entry_close = int(position["trade_id"].rsplit(":", 2)[-2]) / 1000
            reason = must_exit(entry_close, close_time, offset, cfg)
            if reason:
                action, extra = "time_exit", {"reason": reason}
                signal = BarSignal(position["side"], bars[-1]["close"], 1.0, None)
        else:
            day = int((candle + offset) // 86400)
            today = 0
            for p in self.db.positions_history(50):
                if p["instance"] == stream.instance and p["tv_symbol"] == stream.tv_symbol:
                    t = int(p["trade_id"].rsplit(":", 2)[-2]) / 1000 - stream.seconds
                    today += int((t + offset) // 86400) == day
            mid = self.broker.rates(rule.broker_symbol, "15", 600)
            high = self.broker.rates(rule.broker_symbol, "60", 1500) if cfg.use_c1 else []
            state = confluence_state(bars, mid, high, stream.seconds, offset, today, cfg)
            if state is None:
                raise Retryable("engine_history_too_short")
            if state.entry:
                tick = symbol.tick_size
                action = "entry"
                signal = BarSignal(state.entry, state.close, max(1.0, float(math.ceil(state.stop_dist / tick - 1e-9))),
                                   max(1.0, float(math.ceil(cfg.target_r * state.stop_dist / tick - 1e-9))))
                sign = 1 if state.entry == "LONG" else -1
                extra = {"pattern": state.reason, "stop": state.close - sign * state.stop_dist,
                         "target": state.close + sign * cfg.target_r * state.stop_dist}
        if not action:
            self.db.set_state(key, candle)
            return None
        alert = self.build_alert(stream, action, signal, position, close_time, symbol.tick_size, now)
        return {"alert": alert, "rule": rule, "watch_only": watch_only, "key": key, "candle": candle, "extra": extra}

    def poll_daily(self, stream, bars, rule, symbol, key, candle, close_time, now, watch_only):
        """Gold daily-bar strategies: enter on the day's first 1-hour candle; exits checked every candle."""
        cfg = stream.daily
        days = self.broker.rates(rule.broker_symbol, "1440", 300)
        position = self.journal_position(stream)
        action, extra, signal = None, None, None
        if position:
            entry_close = int(position["trade_id"].rsplit(":", 2)[-2]) / 1000
            reason = daily_exit(bars, days, entry_close - stream.seconds, cfg)
            if reason:
                action, extra = "time_exit", {"reason": reason}
                signal = BarSignal(position["side"], bars[-1]["close"], 1.0, None)
        else:
            state = daily_state(bars, days, self.settings.mt5_server_utc_offset_seconds, cfg)
            if state is None:
                raise Retryable("engine_history_too_short")
            if state.entry and state.stop_dist > 0:
                action = "entry"
                signal = BarSignal(state.entry, state.close,
                                   max(1.0, float(math.ceil(state.stop_dist / symbol.tick_size - 1e-9))), None)
                extra = {"pattern": state.reason, "stop": state.close - state.stop_dist, "target": None}
        if not action:
            self.db.set_state(key, candle)
            return None
        alert = self.build_alert(stream, action, signal, position, close_time, symbol.tick_size, now)
        return {"alert": alert, "rule": rule, "watch_only": watch_only, "key": key, "candle": candle, "extra": extra}

    def journal_position(self, stream):
        matches = [
            p
            for p in self.db.open_positions()
            if p["instance"] == stream.instance and p["tv_symbol"] == stream.tv_symbol
        ]
        return matches[0] if matches else None

    def build_alert(self, stream, action, signal, position, close_time, tick_size, now):
        close_ms = int(round(close_time * 1000))
        if action in ("close", "time_exit"):
            event = "date_end" if action == "time_exit" else "opposite_signal"
            trade_id, side, previous = position["trade_id"], position["side"], None
            loss_ticks = max(1.0, float(math.ceil(position["stop_distance"] / tick_size - 1e-9)))
            target = position["target_distance"]
            profit_ticks = None if target is None else max(1.0, float(math.ceil(target / tick_size - 1e-9)))
        else:
            side, event = signal.side, action
            trade_id = (
                f"bytefx:1.1:{stream.instance}:{stream.tv_symbol}:{stream.timeframe}:{close_ms}:{side}"
            )
            previous = position["trade_id"] if action == "reverse" else None
            loss_ticks, profit_ticks = signal.loss_ticks, signal.profit_ticks
        long_trade = side == "LONG"
        entry = event in ENTRY_EVENTS
        context = dict(
            source="mt5_engine",
            strategy={"patterns": "classic_chart_patterns", "meanrev": "mean_reversion_rsi2",
                      "breakout": "asian_range_breakout", "fibpivot": "fibonacci_pivot_levels",
                      "confluence": "confluence7_trend_pullback", "daily": "gold_daily_" + stream.daily.mode}.get(
                stream.strategy, "bytefx_ut_multi_asset"),
            version="1.1.0",
            instance=stream.instance,
            event_id=trade_id + ":" + event,
            trade_id=trade_id,
            event=event,
            side=side,
            symbol=stream.tv_symbol,
            timeframe=stream.timeframe,
            signal_time_ms=close_ms,
            reference_price=signal.close,
            stop_ticks=loss_ticks,
            target_ticks=profit_ticks,
            tick_size=tick_size,
            stop_loss=None,
            take_profit=None,
            risk_percent=stream.risk_percent,
            previous_trade_id=previous,
            exit_owner="broker_fixed",
        )
        return AlertEnvelope.model_validate(
            dict(
                context=context,
                fill_price=signal.close,
                action="buy" if long_trade == entry else "sell",
                contracts=1.0,
                position=("long" if long_trade else "short") if entry else "flat",
                position_size=1.0 if entry else 0.0,
                previous_position=(("short" if long_trade else "long") if event == "reverse" else "flat")
                if entry
                else ("long" if long_trade else "short"),
                sent_at=datetime.fromtimestamp(now, timezone.utc),
            )
        )

    def emit(self, alert, rule, now, *, watch_only=False, extra=None):
        sig = alert.context
        details = {
            **(extra or {}),
            "event_id": sig.event_id,
            "event": sig.event,
            "side": sig.side,
            "symbol": sig.symbol,
            "timeframe": sig.timeframe,
            "candle_close_utc": datetime.fromtimestamp(sig.signal_time_ms / 1000, timezone.utc).isoformat(),
            "reference_price": sig.reference_price,
            "stop_ticks": sig.stop_ticks,
            "target_ticks": sig.target_ticks,
        }
        if self.mode != "trade" or watch_only:
            self.db.audit("engine_signal_watch_only", details, now)
            log.info("engine_signal_watch_only", extra={"event_id": sig.event_id, "status": sig.event})
            return
        self.symbols.resolve(sig.symbol, require_enabled=sig.event in ENTRY_EVENTS)
        row, duplicate = self.db.enqueue(alert, rule.broker_symbol, now, self.settings.max_queue_size)
        if not duplicate:
            self.db.audit("engine_signal_queued", {**details, "event_pk": row["id"]}, now)
            log.info("engine_signal_queued", extra={"event_pk": row["id"], "event_id": sig.event_id})
