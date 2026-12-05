"""News filter: economic calendar + gold/silver headlines.

The worker runs `NewsFeeder` in a background thread (network calls never slow the trading loop).
It stores the week's calendar and recent headlines in the journal state table:

- `news_calendar`  {fetched_at, error, events: [{title, country, impact, time, forecast, previous}]}
- `news_headlines` {fetched_at, error, items: [{title, source, link, published, tags}]}
- `news_settings`  dashboard settings (DEFAULTS below)

Two rules use the calendar (high-impact events of a symbol's currencies by default):
1. `blackout`: no new entries from `block_before_min` before to `block_after_min` after the release.
2. `protect_due`: from `protect_min` before the release, open trades are closed by the worker:
   only those in profit ("profit", default) or all of them ("all").
Gold, silver and US stocks count as USD; an FX pair counts as both of its currencies.
If the calendar cannot be downloaded the rules simply do nothing (the dashboard shows the error).
"""

import logging
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime

log = logging.getLogger(__name__)

CALENDAR_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
HEADLINES_URL = ("https://news.google.com/rss/search?q=%28gold+OR+silver+OR+XAUUSD+OR+XAGUSD%29+"
                 "%28price+OR+bullion+OR+ounce+OR+Fed%29+when:2d&hl=en-US&gl=US&ceid=US:en")
CALENDAR_EVERY, HEADLINES_EVERY, RETRY_EVERY = 3600, 600, 300  # the calendar host rate-limits: keep hourly
MAX_BYTES = 3_000_000
MAX_HEADLINES = 60

IMPACTS = ("High", "Medium", "Low")
PROTECT_MODES = ("off", "profit", "all")
DEFAULTS = {
    "enabled": True,          # master switch for both rules
    "impacts": ["High"],      # which calendar impacts block / protect
    "block_before_min": 30,
    "block_after_min": 30,
    "protect_mode": "profit",
    "protect_min": 15,
}
LIMITS = {"block_before_min": (0, 240), "block_after_min": (0, 240), "protect_min": (1, 240)}
FX = {"USD", "EUR", "GBP", "JPY", "AUD", "NZD", "CAD", "CHF", "CNH", "CNY"}


# ---------------------------------------------------------------- settings
def get_settings(db) -> dict:
    saved = db.get_state("news_settings") or {}
    return {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}


def validate_settings(values: dict) -> dict:
    out = {**DEFAULTS}
    for key, value in values.items():
        if key not in DEFAULTS:
            raise ValueError(f"Unknown news setting {key}")
        out[key] = value
    if not isinstance(out["enabled"], bool):
        raise ValueError("enabled must be true or false")
    impacts = out["impacts"]
    if not isinstance(impacts, list) or not impacts or any(i not in IMPACTS for i in impacts):
        raise ValueError("Choose at least one impact: High, Medium or Low")
    out["impacts"] = [i for i in IMPACTS if i in impacts]
    if out["protect_mode"] not in PROTECT_MODES:
        raise ValueError("protect_mode must be off, profit or all")
    for key, (low, high) in LIMITS.items():
        if not isinstance(out[key], int) or isinstance(out[key], bool) or not low <= out[key] <= high:
            raise ValueError(f"{key} must be a whole number of minutes from {low} to {high}")
    return out


# ---------------------------------------------------------------- symbols
def symbol_currencies(broker_symbol: str) -> set[str]:
    s = (broker_symbol or "").upper()
    if s.startswith(("XAU", "XAG", "XPT", "XPD")):
        return {"USD"}
    if len(s) >= 6 and s[:3] in FX and s[3:6] in FX:
        return {_country(s[:3]), _country(s[3:6])}
    return {"USD"}  # US stocks and indices are priced in USD and move on US data


def _country(code: str) -> str:
    return "CNY" if code == "CNH" else code  # the calendar lists China as CNY


# ---------------------------------------------------------------- calendar
def parse_calendar(items) -> list[dict]:
    events = []
    for item in items if isinstance(items, list) else []:
        try:
            when = datetime.fromisoformat(str(item["date"])).timestamp()
        except (KeyError, TypeError, ValueError):
            continue
        events.append({
            "title": str(item.get("title", ""))[:200],
            "country": str(item.get("country", ""))[:8],
            "impact": str(item.get("impact", ""))[:16],
            "time": when,
            "forecast": str(item.get("forecast") or "")[:32],
            "previous": str(item.get("previous") or "")[:32],
        })
    events.sort(key=lambda e: e["time"])
    return events


def events(db) -> list[dict]:
    return (db.get_state("news_calendar") or {}).get("events", [])


def _matches(event, currencies, impacts) -> bool:
    return event.get("country") in currencies and event.get("impact") in impacts


def blackout(db, broker_symbol: str, now: float, cfg: dict | None = None) -> dict | None:
    """The news event blocking new entries on this symbol right now, or None."""
    cfg = cfg or get_settings(db)
    if not cfg["enabled"]:
        return None
    currencies = symbol_currencies(broker_symbol)
    for event in events(db):
        if (_matches(event, currencies, cfg["impacts"])
                and event["time"] - cfg["block_before_min"] * 60 <= now <= event["time"] + cfg["block_after_min"] * 60):
            return event
    return None


def protect_due(db, broker_symbol: str, now: float, cfg: dict | None = None) -> dict | None:
    """The upcoming event open trades on this symbol must be protected from (release not yet out)."""
    cfg = cfg or get_settings(db)
    if not cfg["enabled"] or cfg["protect_mode"] == "off":
        return None
    currencies = symbol_currencies(broker_symbol)
    for event in events(db):
        if _matches(event, currencies, cfg["impacts"]) and event["time"] - cfg["protect_min"] * 60 <= now < event["time"]:
            return event
    return None


def describe(event: dict) -> str:
    return f"{event['country']} {event['title']}"


# ---------------------------------------------------------------- headlines
def parse_headlines(data: bytes) -> list[dict]:
    root = ET.fromstring(data)
    items = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        source = (item.findtext("source") or "").strip()
        if source and title.endswith(" - " + source):
            title = title[: -len(source) - 3].strip()
        try:
            published = parsedate_to_datetime(item.findtext("pubDate") or "").timestamp()
        except (TypeError, ValueError):
            published = None
        lower = title.lower()
        tags = [t for t in ("gold", "silver") if t in lower]
        if not title or not tags:
            continue  # only stories that are actually about gold or silver
        link = (item.findtext("link") or "").strip()
        items.append({"title": title[:300], "source": source[:80],
                      "link": link if link.startswith("https://") else "", "published": published, "tags": tags})
    items.sort(key=lambda i: i["published"] or 0, reverse=True)
    seen, unique = set(), []
    for i in items:
        if i["title"].lower() not in seen:
            seen.add(i["title"].lower())
            unique.append(i)
    return unique[:MAX_HEADLINES]


# ---------------------------------------------------------------- feeder
class NewsFeeder:
    """Background downloader. Never raises into the worker; failures are stored for the dashboard."""

    def __init__(self, db, *, clock=time.time, client=None):
        self.db, self.clock = db, clock
        self.client = client
        self.stop = threading.Event()
        self.thread = None

    def _get(self, url: str) -> bytes:
        import httpx

        client = self.client or httpx
        response = client.get(url, timeout=20, follow_redirects=True,
                              headers={"User-Agent": "Mozilla/5.0 (news reader)"})
        response.raise_for_status()
        if len(response.content) > MAX_BYTES:
            raise ValueError("response_too_large")
        return response.content

    def _due(self, key: str, every: int) -> bool:
        state = self.db.get_state(key) or {}
        last = state.get("attempted_at") or 0
        wait = every if not state.get("error") else RETRY_EVERY
        return self.clock() - last >= wait

    def refresh_calendar(self):
        import json

        previous = self.db.get_state("news_calendar") or {}
        now = self.clock()
        try:
            found = parse_calendar(json.loads(self._get(CALENDAR_URL)))
            if not found:
                raise ValueError("calendar_empty")
            self.db.set_state("news_calendar", {"fetched_at": now, "attempted_at": now, "error": None,
                                                "events": found})
        except Exception as exc:  # keep the last good calendar
            log.warning("news_calendar_failed", extra={"reason": str(exc)[:200]})
            self.db.set_state("news_calendar", {**previous, "attempted_at": now, "error": str(exc)[:200]})

    def refresh_headlines(self):
        previous = self.db.get_state("news_headlines") or {}
        now = self.clock()
        try:
            items = parse_headlines(self._get(HEADLINES_URL))
            self.db.set_state("news_headlines", {"fetched_at": now, "attempted_at": now, "error": None,
                                                 "items": items})
        except Exception as exc:
            log.warning("news_headlines_failed", extra={"reason": str(exc)[:200]})
            self.db.set_state("news_headlines", {**previous, "attempted_at": now, "error": str(exc)[:200]})

    def run_once(self):
        if self._due("news_calendar", CALENDAR_EVERY):
            self.refresh_calendar()
        if self._due("news_headlines", HEADLINES_EVERY):
            self.refresh_headlines()

    def _loop(self):
        while not self.stop.is_set():
            try:
                self.run_once()
            except Exception:
                log.exception("news_feeder_failed")
            self.stop.wait(30)

    def start(self):
        self.thread = threading.Thread(target=self._loop, name="news-feeder", daemon=True)
        self.thread.start()
        return self
