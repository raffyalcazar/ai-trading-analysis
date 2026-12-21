"""NYSE session awareness (holidays, early closes) using exchange_calendars."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import cache

import exchange_calendars as xcals
import pandas as pd


@cache
def nyse():
    return xcals.get_calendar("XNYS")


@dataclass(frozen=True)
class Session:
    day: date
    open: datetime
    close: datetime

    def fraction_elapsed(self, now: datetime) -> float:
        total = (self.close - self.open).total_seconds()
        done = (min(now, self.close) - self.open).total_seconds()
        return max(0.0, min(1.0, done / total))


def session_for(day: date) -> Session | None:
    cal = nyse()
    label = pd.Timestamp(day)
    if not cal.is_session(label):
        return None
    open_, close = cal.session_open_close(label)
    return Session(day=day, open=open_.to_pydatetime(), close=close.to_pydatetime())


def intraday_session(now: datetime, grace: timedelta = timedelta(minutes=30)) -> Session | None:
    """The session that is open at `now` (UTC-aware), allowing `grace` after the close
    because GitHub's scheduled runs can start late."""
    ny_day = pd.Timestamp(now).tz_convert("America/New_York").date()
    session = session_for(ny_day)
    if session and session.open <= now <= session.close + grace:
        return session
    return None


def last_closed_session(now: datetime, max_age: timedelta = timedelta(hours=12)) -> Session | None:
    """The most recent session that closed before `now` and not more than `max_age` ago."""
    ny_day = pd.Timestamp(now).tz_convert("America/New_York").date()
    for offset in range(0, 5):
        session = session_for(ny_day - timedelta(days=offset))
        if session and session.close <= now:
            return session if now - session.close <= max_age else None
    return None
