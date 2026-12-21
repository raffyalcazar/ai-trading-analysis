import numpy as np
import pandas as pd
import pytest

from trading_analysis.indicators import compute_indicators


def bars(n: int = 260) -> pd.DataFrame:
    close = np.linspace(100, 150, n)
    return pd.DataFrame(
        {
            "Open": close,
            "High": close + 1,
            "Low": close - 1,
            "Close": close,
            "Volume": np.full(n, 1_000, dtype="int64"),
        },
        index=pd.bdate_range("2025-01-01", periods=n),
    )


def test_indicators_and_projected_intraday_volume():
    df = compute_indicators(bars(), session_fraction=0.5)
    last = df.iloc[-1]
    assert last["sma200"] < last["sma50"] < last["close"]
    assert last["volume_ratio"] == pytest.approx(2.0)  # half a day's volume, projected
    assert df["volume_ratio"].iloc[-2] == pytest.approx(1.0)


def test_too_little_history_is_rejected():
    with pytest.raises(ValueError, match="at least"):
        compute_indicators(bars(10))
