"""Small JSON state persisted between runs (via the GitHub Actions cache): alert de-duplication,
per-day alert log, end-of-day marker, and a fundamentals cache."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from trading_analysis.news import TickerSentiment, empty_news_state, prune_news
from trading_analysis.signals import Signal

logger = logging.getLogger(__name__)

KEEP_DAYS = 10


def empty_state() -> dict[str, Any]:
    return {
        "version": 1,
        "alerts": {},
        "daily_alerts": {},
        "eod_sent": None,
        "growth": {},
        "news": empty_news_state(),
    }


def load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return empty_state()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("State file unreadable (%s); starting fresh", exc)
        return empty_state()
    state = empty_state()
    state.update({k: v for k, v in data.items() if k in state})
    state["news"] = {**empty_news_state(), **state["news"]}
    return state


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")


def select_new_alerts(
    signals: list[Signal], state: dict[str, Any], now: datetime, cooldown_hours: float
) -> list[Signal]:
    """Signals worth a loud alert, updating `state`.

    A signal alerts the first time it appears. While it stays active it is not re-alerted; it
    alerts again only after it has been absent for `cooldown_hours` (e.g. it went away and came
    back, or across a weekend).
    """
    alerts: dict[str, dict[str, str]] = state["alerts"]
    cooldown = timedelta(hours=cooldown_hours)
    stamp = now.isoformat()
    new = []
    for s in signals:
        entry = alerts.get(s.key)
        if entry is None or now - datetime.fromisoformat(entry["seen"]) >= cooldown:
            new.append(s)
            alerts[s.key] = {"alerted": stamp, "seen": stamp}
        else:
            entry["seen"] = stamp
    return new


def record_daily_alerts(state: dict[str, Any], day: str, signals: list[Signal]) -> None:
    log = state["daily_alerts"].setdefault(day, [])
    for s in signals:
        entry = f"{s.action.value} {s.ticker} - {s.title}"
        if entry not in log:
            log.append(entry)


def record_daily_news(state: dict[str, Any], day: str, alerts: list[TickerSentiment]) -> None:
    log = state["daily_alerts"].setdefault(day, [])
    for s in alerts:
        title = s.headline.title if s.headline else s.reason
        entry = f"NEWS {s.ticker} ({s.label}) - {title}"
        if entry not in log:
            log.append(entry)


def prune(state: dict[str, Any], now: datetime) -> None:
    cutoff = now - timedelta(days=KEEP_DAYS)
    state["alerts"] = {
        k: v
        for k, v in state["alerts"].items()
        if isinstance(v, dict) and datetime.fromisoformat(v["seen"]) >= cutoff
    }
    cutoff_day = cutoff.date().isoformat()
    state["daily_alerts"] = {k: v for k, v in state["daily_alerts"].items() if k >= cutoff_day}
    prune_news(state["news"], now, KEEP_DAYS)
