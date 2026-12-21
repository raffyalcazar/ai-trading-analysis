"""Strategy configuration (thresholds, watchlist, scan) and runtime settings from env vars."""

from __future__ import annotations

import os
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

import yaml

DEFAULT_GEMINI_MODEL = "gemini-flash-latest"


@dataclass(frozen=True)
class LongTermRules:
    pullback_to_sma50_pct: float = 2.0
    pullback_max_rsi: float = 50.0
    # A new alert fires each time a deeper level is reached.
    fund_dip_levels_pct: tuple[float, ...] = (5.0, 10.0, 15.0, 20.0, 30.0)
    stock_dip_levels_pct: tuple[float, ...] = (12.0, 20.0, 30.0)
    cross_lookback_days: int = 5
    below_sma200_days: int = 3
    max_single_name_pct: float = 25.0
    max_sector_fund_pct: float = 30.0


@dataclass(frozen=True)
class SwingRules:
    rsi_oversold: float = 30.0
    rsi_overbought: float = 70.0
    oversold_lookback_days: int = 3
    lower_band_pband_max: float = 0.2
    overbought_pband_min: float = 1.0
    adx_strong_trend: float = 28.0
    breakout_lookback_days: int = 20
    breakout_volume_ratio: float = 1.5
    atr_stop_multiple: float = 2.0
    take_profit_pct: float = 15.0
    hard_stop_loss_pct: float = 10.0
    trailing_atr_multiple: float = 3.0
    trailing_lookback_days: int = 20


@dataclass(frozen=True)
class GrowthRules:
    min_revenue_growth_pct: float = 10.0
    strong_revenue_growth_pct: float = 20.0
    min_earnings_growth_pct: float = 10.0
    min_roe_pct: float = 15.0
    max_peg: float = 2.0
    min_analyst_upside_pct: float = 10.0
    min_score_for_buy: int = 50
    cache_days: int = 3


@dataclass(frozen=True)
class Watchlist:
    funds: tuple[str, ...] = ()
    stocks: tuple[str, ...] = ()


@dataclass(frozen=True)
class ScanConfig:
    enabled: bool = True
    include_sp500: bool = True
    extra_tickers: tuple[str, ...] = ()
    fundamentals_top_n: int = 30
    max_candidates: int = 10


@dataclass(frozen=True)
class AlertConfig:
    cooldown_hours: float = 20.0
    benchmarks: tuple[str, ...] = ("SPY", "QQQ")
    display_timezone: str = "Asia/Manila"


@dataclass(frozen=True)
class NewsConfig:
    enabled: bool = True
    model: str = "gemini-flash-lite-latest"
    headlines_per_ticker: int = 6
    max_age_hours: float = 48.0
    note_threshold: float = 0.4
    alert_threshold: float = 0.6
    alert_watchlist: bool = True
    # Hard cap on sentiment calls per Pacific-time day (when Gemini's daily quota resets).
    daily_call_budget: int = 20
    # After a Gemini quota error, score at most hourly for this many days.
    hourly_after_quota_error_days: int = 7


@dataclass(frozen=True)
class StrategyConfig:
    long_term: LongTermRules = field(default_factory=LongTermRules)
    swing: SwingRules = field(default_factory=SwingRules)
    growth: GrowthRules = field(default_factory=GrowthRules)
    watchlist: Watchlist = field(default_factory=Watchlist)
    scan: ScanConfig = field(default_factory=ScanConfig)
    alerts: AlertConfig = field(default_factory=AlertConfig)
    news: NewsConfig = field(default_factory=NewsConfig)


def _build(cls: type, data: dict[str, Any] | None, section: str) -> Any:
    data = data or {}
    allowed = {f.name: f for f in fields(cls)}
    unknown = set(data) - set(allowed)
    if unknown:
        raise ValueError(f"Unknown key(s) in '{section}': {', '.join(sorted(unknown))}")
    kwargs: dict[str, Any] = {}
    for name, value in data.items():
        if isinstance(value, list):
            value = tuple(v.strip().upper() if isinstance(v, str) else float(v) for v in value)
        kwargs[name] = value
    return cls(**kwargs)


def strategy_from_dict(data: dict[str, Any] | None) -> StrategyConfig:
    data = data or {}
    sections = {
        "long_term": LongTermRules,
        "swing": SwingRules,
        "growth": GrowthRules,
        "watchlist": Watchlist,
        "scan": ScanConfig,
        "alerts": AlertConfig,
        "news": NewsConfig,
    }
    unknown = set(data) - set(sections)
    if unknown:
        raise ValueError(f"Unknown section(s) in strategy config: {', '.join(sorted(unknown))}")
    return StrategyConfig(**{k: _build(cls, data.get(k), k) for k, cls in sections.items()})


def load_strategy(path: Path) -> StrategyConfig:
    with path.open(encoding="utf-8") as fh:
        return strategy_from_dict(yaml.safe_load(fh))


@dataclass(frozen=True)
class Settings:
    telegram_bot_token: str | None
    telegram_chat_id: str | None
    gemini_api_key: str | None
    gemini_model: str
    portfolio_yaml: str | None

    @classmethod
    def from_env(cls) -> Settings:
        def env(name: str) -> str | None:
            value = os.environ.get(name, "").strip()
            return value or None

        return cls(
            telegram_bot_token=env("TELEGRAM_BOT_TOKEN"),
            telegram_chat_id=env("TELEGRAM_CHAT_ID"),
            gemini_api_key=env("GEMINI_API_KEY"),
            gemini_model=env("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL,
            portfolio_yaml=env("PORTFOLIO_YAML"),
        )
