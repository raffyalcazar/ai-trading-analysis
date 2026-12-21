"""Market data from Yahoo Finance (via yfinance) and the S&P 500 constituent list."""

from __future__ import annotations

import io
import logging
import time
from collections.abc import Iterable
from datetime import date
from typing import Any

import pandas as pd
import requests
import yfinance as yf

logger = logging.getLogger(__name__)

SP500_CSV_URL = (
    "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
)
BATCH_SIZE = 100


def _split_frame(raw: pd.DataFrame, tickers: list[str]) -> dict[str, pd.DataFrame]:
    out: dict[str, pd.DataFrame] = {}
    if raw is None or raw.empty:
        return out
    if not isinstance(raw.columns, pd.MultiIndex):
        frames = {tickers[0]: raw} if len(tickers) == 1 else {}
    else:
        level0 = set(raw.columns.get_level_values(0))
        frames = {t: raw[t] for t in tickers if t in level0}
    for ticker, frame in frames.items():
        frame = frame.dropna(subset=["Close"])
        if not frame.empty:
            out[ticker] = frame
    return out


def download_history(
    tickers: Iterable[str], period: str = "2y", retries: int = 2
) -> dict[str, pd.DataFrame]:
    """Daily OHLCV bars per ticker. During market hours the last bar is today's partial bar."""
    unique = sorted({t.upper() for t in tickers})
    result: dict[str, pd.DataFrame] = {}
    for start in range(0, len(unique), BATCH_SIZE):
        batch = unique[start : start + BATCH_SIZE]
        pending = list(batch)
        for attempt in range(retries + 1):
            if not pending:
                break
            try:
                raw = yf.download(
                    pending,
                    period=period,
                    interval="1d",
                    auto_adjust=True,
                    group_by="ticker",
                    progress=False,
                    threads=True,
                )
            except Exception as exc:  # yfinance raises a variety of network errors
                logger.warning("Download failed for %d tickers: %s", len(pending), exc)
                raw = None
            got = _split_frame(raw, pending) if raw is not None else {}
            result.update(got)
            pending = [t for t in pending if t not in got]
            if pending and attempt < retries:
                time.sleep(2 * (attempt + 1))
        if pending:
            logger.warning("No data for: %s", ", ".join(pending))
    return result


def trim_to(history: dict[str, pd.DataFrame], as_of: date | None) -> dict[str, pd.DataFrame]:
    """Drop bars after `as_of` so a report for a past session ignores today's partial bar."""
    if as_of is None:
        return history
    cutoff = pd.Timestamp(as_of)
    out = {}
    for ticker, df in history.items():
        index = df.index.tz_localize(None) if df.index.tz is not None else df.index
        trimmed = df[index.normalize() <= cutoff]
        if not trimmed.empty:
            out[ticker] = trimmed
    return out


def latest_quotes(history: dict[str, pd.DataFrame]) -> dict[str, tuple[float, float]]:
    """ticker -> (last close/price, previous close)."""
    quotes = {}
    for ticker, df in history.items():
        closes = df["Close"].dropna()
        if len(closes) >= 2:
            quotes[ticker] = (float(closes.iloc[-1]), float(closes.iloc[-2]))
    return quotes


def fetch_info(ticker: str) -> dict[str, Any]:
    try:
        return dict(yf.Ticker(ticker).info or {})
    except Exception as exc:
        logger.warning("Could not fetch fundamentals for %s: %s", ticker, exc)
        return {}


def load_sp500_tickers(timeout: float = 20) -> list[str]:
    """S&P 500 symbols in Yahoo format (BRK.B -> BRK-B). Returns [] on failure."""
    try:
        resp = requests.get(SP500_CSV_URL, timeout=timeout)
        resp.raise_for_status()
        frame = pd.read_csv(io.StringIO(resp.text))
        return sorted({str(s).strip().replace(".", "-") for s in frame["Symbol"].dropna()})
    except Exception as exc:
        logger.warning("Could not load S&P 500 list: %s", exc)
        return []
