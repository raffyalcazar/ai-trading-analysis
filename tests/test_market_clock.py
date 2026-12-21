from datetime import UTC, date, datetime

from trading_analysis.market_clock import intraday_session, last_closed_session, session_for


def test_holidays_and_weekends_have_no_session():
    assert session_for(date(2026, 12, 25)) is None  # Christmas
    assert session_for(date(2026, 12, 26)) is None  # Saturday


def test_intraday_window_includes_grace_after_close():
    # 21 Dec 2026 is a regular session: 14:30-21:00 UTC (EST).
    assert intraday_session(datetime(2026, 12, 21, 14, 0, tzinfo=UTC)) is None
    session = intraday_session(datetime(2026, 12, 21, 17, 45, tzinfo=UTC))
    assert session is not None
    assert session.fraction_elapsed(datetime(2026, 12, 21, 17, 45, tzinfo=UTC)) == 0.5
    assert intraday_session(datetime(2026, 12, 21, 21, 20, tzinfo=UTC)) is not None
    assert intraday_session(datetime(2026, 12, 21, 21, 45, tzinfo=UTC)) is None


def test_early_close_day_is_respected():
    # Day after Thanksgiving 2026 closes at 13:00 ET (18:00 UTC).
    session = session_for(date(2026, 11, 27))
    assert session.close == datetime(2026, 11, 27, 18, 0, tzinfo=UTC)


def test_last_closed_session_skips_weekend_but_not_too_old():
    monday_evening = datetime(2026, 12, 21, 21, 20, tzinfo=UTC)
    assert last_closed_session(monday_evening).day == date(2026, 12, 21)
    saturday = datetime(2026, 12, 26, 15, 0, tzinfo=UTC)
    assert last_closed_session(saturday) is None
