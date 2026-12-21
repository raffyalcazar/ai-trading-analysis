"""Technical indicators computed from daily OHLCV bars using the `ta` library."""

from __future__ import annotations

import pandas as pd
from ta.momentum import RSIIndicator
from ta.trend import MACD, ADXIndicator, SMAIndicator
from ta.volatility import AverageTrueRange, BollingerBands

REQUIRED_COLUMNS = ("Open", "High", "Low", "Close", "Volume")
MIN_ROWS = 30


def compute_indicators(bars: pd.DataFrame, session_fraction: float = 1.0) -> pd.DataFrame:
    """Return a frame with lower-case price columns plus indicator columns.

    session_fraction (0-1] is how much of today's session has elapsed; the last bar's volume is
    scaled by it so intraday volume ratios are comparable with full-day averages.
    """
    missing = [c for c in REQUIRED_COLUMNS if c not in bars.columns]
    if missing:
        raise ValueError(f"Missing OHLCV columns: {missing}")
    df = bars.loc[:, list(REQUIRED_COLUMNS)].dropna(subset=["Close"]).copy()
    if len(df) < MIN_ROWS:
        raise ValueError(f"Need at least {MIN_ROWS} bars, got {len(df)}")
    df.columns = [c.lower() for c in df.columns]
    close, high, low, volume = df["close"], df["high"], df["low"], df["volume"]

    df["sma50"] = SMAIndicator(close, 50).sma_indicator()
    df["sma200"] = SMAIndicator(close, 200).sma_indicator()
    df["rsi"] = RSIIndicator(close, 14).rsi()
    macd = MACD(close)
    df["macd"] = macd.macd()
    df["macd_signal"] = macd.macd_signal()
    df["macd_diff"] = macd.macd_diff()
    bb = BollingerBands(close, 20, 2)
    df["bb_low"] = bb.bollinger_lband()
    df["bb_mid"] = bb.bollinger_mavg()
    df["bb_high"] = bb.bollinger_hband()
    df["bb_pband"] = bb.bollinger_pband()
    df["atr"] = AverageTrueRange(high, low, close, 14).average_true_range()
    adx = ADXIndicator(high, low, close, 14)
    df["adx"] = adx.adx()
    df["adx_pos"] = adx.adx_pos()
    df["adx_neg"] = adx.adx_neg()

    df["prior_high_20"] = high.shift(1).rolling(20).max()
    df["highest_close_20"] = close.rolling(20).max()
    df["high_52w"] = high.rolling(252, min_periods=200).max()
    df["drawdown_52w_pct"] = (close / df["high_52w"] - 1) * 100
    df["return_6m_pct"] = (close / close.shift(126) - 1) * 100

    fraction = min(max(session_fraction, 0.05), 1.0)
    projected = volume.astype("float64")
    projected.iloc[-1] = volume.iloc[-1] / fraction
    df["volume_projected"] = projected
    df["vol_avg20"] = volume.shift(1).rolling(20).mean()
    df["volume_ratio"] = df["volume_projected"] / df["vol_avg20"]
    return df


def trend_label(row: pd.Series) -> str:
    close, sma50, sma200 = row["close"], row["sma50"], row["sma200"]
    if pd.isna(sma50) or pd.isna(sma200):
        return "n/a"
    if close > sma50 > sma200:
        return "Uptrend"
    if close < sma50 < sma200:
        return "Downtrend"
    return "Mixed"
