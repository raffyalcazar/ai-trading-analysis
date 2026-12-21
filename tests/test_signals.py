from frames import make_frame

from trading_analysis.fundamentals import GrowthScore
from trading_analysis.portfolio import Holding
from trading_analysis.signals import (
    Action,
    apply_growth,
    concentration_signals,
    evaluate_ticker,
    long_term_buy,
    swing_buy,
    swing_sell,
)


def rules_of(signals):
    return {s.rule for s in signals}


def test_fund_dip_uses_deepest_level_reached_and_notes_weak_trend(cfg):
    df = make_frame(close=85.0, drawdown_52w_pct=-16.0)  # below sma200 (90)
    [signal] = long_term_buy("QQQ", df, is_fund=True, rules=cfg.long_term)
    assert signal.rule == "dip_15"
    assert signal.key == "QQQ:long_term:dip_15"
    assert "tranches" in signal.reason


def test_stock_dip_requires_intact_uptrend(cfg):
    broken = make_frame(close=80.0, drawdown_52w_pct=-25.0, sma50=85.0, sma200=90.0)
    intact = make_frame(close=80.0, drawdown_52w_pct=-25.0, sma50=95.0, sma200=90.0)
    assert not any(
        s.rule.startswith("dip_") for s in long_term_buy("X", broken, False, cfg.long_term)
    )
    assert "dip_20" in rules_of(long_term_buy("X", intact, False, cfg.long_term))


def test_pullback_to_sma50_in_uptrend(cfg):
    df = make_frame(close=96.0, sma50=95.0, sma200=90.0, rsi=45.0)
    assert "pullback_sma50" in rules_of(long_term_buy("X", df, False, cfg.long_term))
    hot = make_frame(close=96.0, sma50=95.0, sma200=90.0, rsi=65.0)
    assert "pullback_sma50" not in rules_of(long_term_buy("X", hot, False, cfg.long_term))


def test_golden_cross_detected_within_lookback(cfg):
    df = make_frame(tail={"sma50": [89.0, 89.5, 90.5], "sma200": [90.0, 90.0, 90.0]})
    assert "golden_cross" in rules_of(long_term_buy("X", df, False, cfg.long_term))


def test_held_company_below_sma200_sells_and_suppresses_buys(cfg):
    df = make_frame(
        tail={"close": [85.0, 84.0, 83.0]}, drawdown_52w_pct=-30.0, sma50=95.0, sma200=90.0
    )
    signals = evaluate_ticker("GOOGL", df, cfg, holding=Holding("GOOGL", 1, 100))
    assert [s.action for s in signals] == [Action.SELL]
    assert signals[0].rule == "below_sma200"


def test_held_fund_is_never_told_to_sell_on_trend_break(cfg):
    df = make_frame(tail={"close": [85.0, 84.0, 83.0]}, drawdown_52w_pct=-8.0)
    spy = Holding("SPY", 1, 600, is_fund=True)
    signals = evaluate_ticker("SPY", df, cfg, holding=spy)
    assert [(s.action, s.rule) for s in signals] == [(Action.BUY, "dip_5")]


def test_swing_oversold_reversal_and_downtrend_guard(cfg):
    setup = {"rsi": [28.0, 26.0, 31.0], "bb_pband": [0.1, 0.05, 0.15]}
    df = make_frame(tail=setup)
    [signal] = swing_buy("AMD", df, cfg.swing)
    assert signal.rule == "oversold_reversal"
    assert signal.stop == 100.0 - 2 * 2.0
    assert signal.target == 100.0

    falling_knife = make_frame(tail=setup, adx=35.0, adx_pos=10.0, adx_neg=30.0)
    assert swing_buy("AMD", falling_knife, cfg.swing) == []


def test_swing_breakout_needs_volume(cfg):
    quiet = make_frame(close=106.0, prior_high_20=105.0, volume_ratio=1.2)
    loud = make_frame(close=106.0, prior_high_20=105.0, volume_ratio=2.0)
    assert swing_buy("X", quiet, cfg.swing) == []
    assert rules_of(swing_buy("X", loud, cfg.swing)) == {"breakout_20d"}


def test_swing_sell_rules(cfg):
    take_profit = make_frame(close=120.0, highest_close_20=120.0)
    assert rules_of(swing_sell("X", take_profit, 100.0, cfg.swing)) == {"take_profit"}

    # stop = max(100 - 2*2, 100*0.9) = 96
    stopped = make_frame(close=95.0)
    assert rules_of(swing_sell("X", stopped, 100.0, cfg.swing)) == {"stop_loss"}

    # in profit, but 3 ATR below the 20-day high close of 115
    trailing = make_frame(close=108.0, highest_close_20=115.0)
    assert rules_of(swing_sell("X", trailing, 100.0, cfg.swing)) == {"trailing_stop"}


def test_weak_growth_turns_long_term_buy_into_watch_but_not_swing(cfg):
    df = make_frame(close=80.0, drawdown_52w_pct=-25.0, sma50=95.0, sma200=90.0)
    breakout = make_frame(close=106.0, prior_high_20=105.0, volume_ratio=2.0)
    signals = long_term_buy("TSLA", df, False, cfg.long_term) + swing_buy(
        "TSLA", breakout, cfg.swing
    )
    weak = {"TSLA": GrowthScore(10, "Weak growth")}
    result = {s.style: s.action for s in apply_growth(signals, weak, cfg.growth)}
    assert result == {"long_term": Action.WATCH, "swing": Action.BUY}


def test_concentration_ignores_fund_remainders_and_flags_sector_funds(cfg):
    exposure = {"XLE (rest)": 40.0, "LLY": 26.0, "MSFT": 5.0}
    signals = concentration_signals(exposure, {"LLY": 1300.0}, cfg.long_term, {"XLE": 42.0})
    assert {(s.ticker, s.rule) for s in signals} == {
        ("LLY", "concentration"),
        ("XLE", "sector_concentration"),
    }
