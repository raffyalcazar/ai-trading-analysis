"""Synthetic indicator frames for rule tests."""

import pandas as pd

BASE_ROW = {
    "open": 100.0,
    "high": 101.0,
    "low": 99.0,
    "close": 100.0,
    "volume": 1_000_000.0,
    "sma50": 95.0,
    "sma200": 90.0,
    "rsi": 55.0,
    "macd": 0.0,
    "macd_signal": 0.0,
    "macd_diff": 0.0,
    "bb_low": 95.0,
    "bb_mid": 100.0,
    "bb_high": 105.0,
    "bb_pband": 0.5,
    "atr": 2.0,
    "adx": 20.0,
    "adx_pos": 20.0,
    "adx_neg": 15.0,
    "prior_high_20": 105.0,
    "highest_close_20": 102.0,
    "high_52w": 105.0,
    "drawdown_52w_pct": -4.8,
    "return_6m_pct": 10.0,
    "volume_projected": 1_000_000.0,
    "vol_avg20": 1_000_000.0,
    "volume_ratio": 1.0,
}


def make_frame(n: int = 30, tail: dict[str, list[float]] | None = None, **last: float):
    """Indicator frame with neutral values. `last` overrides the final row; `tail` overrides the
    last len(values) rows of a column."""
    df = pd.DataFrame([BASE_ROW] * n, index=pd.bdate_range("2026-01-05", periods=n))
    for col, values in (tail or {}).items():
        df.iloc[-len(values) :, df.columns.get_loc(col)] = values
    for col, value in last.items():
        df.iloc[-1, df.columns.get_loc(col)] = value
    return df
