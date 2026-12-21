from datetime import UTC, datetime, timedelta

from trading_analysis.signals import Action, Signal
from trading_analysis.state import empty_state, prune, select_new_alerts

NOW = datetime(2026, 12, 21, 15, 0, tzinfo=UTC)


def sig(rule: str = "dip_5") -> Signal:
    return Signal("SPY", Action.BUY, "long_term", rule, "t", "r", 1.0)


def test_signal_alerts_once_while_it_stays_active():
    state = empty_state()
    assert select_new_alerts([sig()], state, NOW, 20) == [sig()]
    # Still active 30 minutes later and the next morning (overnight gap < cooldown).
    assert select_new_alerts([sig()], state, NOW + timedelta(minutes=30), 20) == []
    assert select_new_alerts([sig()], state, NOW + timedelta(hours=18), 20) == []


def test_signal_realerts_after_being_absent_for_the_cooldown():
    state = empty_state()
    select_new_alerts([sig()], state, NOW, 20)
    later = NOW + timedelta(hours=21)
    assert select_new_alerts([sig()], state, later, 20) == [sig()]


def test_deeper_dip_level_is_a_new_alert():
    state = empty_state()
    select_new_alerts([sig("dip_5")], state, NOW, 20)
    assert select_new_alerts([sig("dip_10")], state, NOW + timedelta(minutes=30), 20) == [
        sig("dip_10")
    ]


def test_prune_drops_old_entries():
    state = empty_state()
    select_new_alerts([sig()], state, NOW - timedelta(days=30), 20)
    state["daily_alerts"]["2026-11-01"] = ["x"]
    prune(state, NOW)
    assert state["alerts"] == {}
    assert state["daily_alerts"] == {}
