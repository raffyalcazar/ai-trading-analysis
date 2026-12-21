"""Rule engine: turns indicator frames and positions into BUY / SELL / TRIM / WATCH signals.

Swing rules adapt the logic of the `rsi_mean_reversion`, `turtle_donchian` and `volume_breakout`
strategies, and long-term rules the `ma_golden_cross` / `bull_trend` / `shrink_pullback` strategies,
from ZhuLinsen/daily_stock_analysis (MIT licence). There they are LLM prompts; here they are
deterministic, testable functions.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum

import pandas as pd

from trading_analysis.config import GrowthRules, LongTermRules, StrategyConfig, SwingRules
from trading_analysis.fundamentals import GrowthScore
from trading_analysis.portfolio import Holding


class Action(StrEnum):
    BUY = "BUY"
    SELL = "SELL"
    TRIM = "TRIM"
    WATCH = "WATCH"


LONG_TERM = "long_term"
SWING = "swing"
PORTFOLIO = "portfolio"


@dataclass(frozen=True)
class Signal:
    ticker: str
    action: Action
    style: str
    rule: str
    title: str
    reason: str
    price: float
    stop: float | None = None
    target: float | None = None
    growth: GrowthScore | None = None

    @property
    def key(self) -> str:
        return f"{self.ticker}:{self.style}:{self.rule}"


def _ok(*values: float) -> bool:
    return all(v is not None and not pd.isna(v) for v in values)


def strong_downtrend(row: pd.Series, rules: SwingRules) -> bool:
    """DSA's regime guard: avoid catching a falling knife in a strong bearish trend."""
    return (
        _ok(row["adx"], row["adx_pos"], row["adx_neg"])
        and row["adx"] >= rules.adx_strong_trend
        and row["adx_neg"] > row["adx_pos"]
    )


def crossed(df: pd.DataFrame, fast: str, slow: str, lookback: int, above: bool) -> bool:
    """True if `fast` crossed `slow` (upwards if above=True) within the last `lookback` bars."""
    diff = (df[fast] - df[slow]).tail(lookback + 1).dropna()
    if len(diff) < 2:
        return False
    if above:
        return bool(diff.iloc[-1] > 0 and (diff.iloc[:-1] <= 0).any())
    return bool(diff.iloc[-1] < 0 and (diff.iloc[:-1] >= 0).any())


def long_term_buy(
    ticker: str, df: pd.DataFrame, is_fund: bool, rules: LongTermRules
) -> list[Signal]:
    row = df.iloc[-1]
    close = float(row["close"])
    out: list[Signal] = []

    if _ok(row["sma50"], row["sma200"], row["rsi"]):
        gap = (close / row["sma50"] - 1) * 100
        if (
            close > row["sma200"]
            and row["sma50"] > row["sma200"]
            and abs(gap) <= rules.pullback_to_sma50_pct
            and row["rsi"] <= rules.pullback_max_rsi
        ):
            out.append(
                Signal(
                    ticker,
                    Action.BUY,
                    LONG_TERM,
                    "pullback_sma50",
                    "Pullback to 50-day average in an uptrend",
                    f"Price {gap:+.1f}% from 50-day avg, above 200-day avg, RSI {row['rsi']:.0f}",
                    close,
                    stop=float(row["sma200"]),
                )
            )

    drawdown = row["drawdown_52w_pct"]
    levels = rules.fund_dip_levels_pct if is_fund else rules.stock_dip_levels_pct
    reached = [lvl for lvl in sorted(levels) if _ok(drawdown) and drawdown <= -lvl]
    uptrend_intact = _ok(row["sma50"], row["sma200"]) and row["sma50"] > row["sma200"]
    if reached and (is_fund or uptrend_intact):
        level = reached[-1]
        if not is_fund:
            context = "long-term uptrend still intact"
        elif _ok(row["sma200"]) and close < row["sma200"]:
            context = "below the 200-day average - consider buying in tranches"
        else:
            context = "index/sector fund on sale"
        out.append(
            Signal(
                ticker,
                Action.BUY,
                LONG_TERM,
                f"dip_{level:g}",
                f"Down {abs(drawdown):.1f}% from 52-week high",
                f"Passed the {level:g}% dip level; {context}",
                close,
            )
        )

    if crossed(df, "sma50", "sma200", rules.cross_lookback_days, above=True):
        out.append(
            Signal(
                ticker,
                Action.BUY,
                LONG_TERM,
                "golden_cross",
                "Golden cross (50-day crossed above 200-day)",
                f"Crossed within the last {rules.cross_lookback_days} sessions",
                close,
            )
        )
    return out


def long_term_sell(ticker: str, df: pd.DataFrame, rules: LongTermRules) -> list[Signal]:
    """Trend-break exits for long-term company positions (funds are accumulated, not timed)."""
    row = df.iloc[-1]
    close = float(row["close"])
    out: list[Signal] = []

    recent = df.tail(rules.below_sma200_days)
    if (
        len(recent) == rules.below_sma200_days
        and recent["sma200"].notna().all()
        and (recent["close"] < recent["sma200"]).all()
    ):
        out.append(
            Signal(
                ticker,
                Action.SELL,
                LONG_TERM,
                "below_sma200",
                f"Below 200-day average for {rules.below_sma200_days}+ sessions",
                f"Long-term trend broken (200-day avg ${row['sma200']:.2f}); review the position",
                close,
            )
        )

    if crossed(df, "sma50", "sma200", rules.cross_lookback_days, above=False):
        out.append(
            Signal(
                ticker,
                Action.SELL,
                LONG_TERM,
                "death_cross",
                "Death cross (50-day crossed below 200-day)",
                f"Crossed within the last {rules.cross_lookback_days} sessions",
                close,
            )
        )
    return out


def swing_buy(ticker: str, df: pd.DataFrame, rules: SwingRules) -> list[Signal]:
    row, prev = df.iloc[-1], df.iloc[-2]
    close = float(row["close"])
    out: list[Signal] = []
    window = df.tail(rules.oversold_lookback_days)

    if (
        _ok(row["rsi"], prev["rsi"], row["atr"], row["bb_mid"])
        and window["rsi"].min() < rules.rsi_oversold
        and window["bb_pband"].min() <= rules.lower_band_pband_max
        and row["rsi"] > prev["rsi"]
        and not strong_downtrend(row, rules)
    ):
        out.append(
            Signal(
                ticker,
                Action.BUY,
                SWING,
                "oversold_reversal",
                "Oversold bounce (RSI turning up near lower Bollinger band)",
                f"RSI {window['rsi'].min():.0f} -> {row['rsi']:.0f}, "
                f"ADX {row['adx']:.0f} (no strong downtrend)",
                close,
                stop=close - rules.atr_stop_multiple * float(row["atr"]),
                target=float(row["bb_mid"]),
            )
        )

    if (
        _ok(row["prior_high_20"], row["volume_ratio"], row["sma50"], row["atr"])
        and close > row["prior_high_20"]
        and row["volume_ratio"] >= rules.breakout_volume_ratio
        and close > row["sma50"]
    ):
        out.append(
            Signal(
                ticker,
                Action.BUY,
                SWING,
                "breakout_20d",
                f"Breakout above {rules.breakout_lookback_days}-day high on strong volume",
                f"Above ${row['prior_high_20']:.2f} with {row['volume_ratio']:.1f}x average volume",
                close,
                stop=close - rules.atr_stop_multiple * float(row["atr"]),
            )
        )
    return out


def swing_sell(ticker: str, df: pd.DataFrame, avg_cost: float, rules: SwingRules) -> list[Signal]:
    row = df.iloc[-1]
    close = float(row["close"])
    gain = (close / avg_cost - 1) * 100
    out: list[Signal] = []

    if gain >= rules.take_profit_pct:
        out.append(
            Signal(
                ticker,
                Action.SELL,
                SWING,
                "take_profit",
                f"Take-profit target reached ({gain:+.1f}%)",
                f"Gain vs average cost ${avg_cost:.2f} is above {rules.take_profit_pct:.0f}%",
                close,
            )
        )

    if _ok(row["atr"]):
        stop = max(
            avg_cost - rules.atr_stop_multiple * float(row["atr"]),
            avg_cost * (1 - rules.hard_stop_loss_pct / 100),
        )
        if close <= stop:
            out.append(
                Signal(
                    ticker,
                    Action.SELL,
                    SWING,
                    "stop_loss",
                    f"Stop-loss hit ({gain:+.1f}%)",
                    f"Price at or below stop ${stop:.2f} "
                    f"(min of {rules.atr_stop_multiple:g}x ATR / {rules.hard_stop_loss_pct:.0f}%)",
                    close,
                    stop=stop,
                )
            )

        if _ok(row["highest_close_20"]) and gain > 0:
            trail = float(row["highest_close_20"]) - rules.trailing_atr_multiple * float(row["atr"])
            if close < trail:
                out.append(
                    Signal(
                        ticker,
                        Action.SELL,
                        SWING,
                        "trailing_stop",
                        "Trailing stop hit (locking in profit)",
                        f"Below ${trail:.2f} "
                        f"({rules.trailing_atr_multiple:g}x ATR from 20-day high close)",
                        close,
                        stop=trail,
                    )
                )

    if (
        _ok(row["rsi"], row["bb_pband"])
        and row["rsi"] >= rules.rsi_overbought
        and row["bb_pband"] >= rules.overbought_pband_min
    ):
        out.append(
            Signal(
                ticker,
                Action.TRIM,
                SWING,
                "overbought",
                "Overbought - consider taking partial profit",
                f"RSI {row['rsi']:.0f}, price above upper Bollinger band",
                close,
            )
        )
    return out


def evaluate_ticker(
    ticker: str,
    df: pd.DataFrame,
    cfg: StrategyConfig,
    *,
    holding: Holding | None = None,
    is_fund: bool = False,
) -> list[Signal]:
    """Signals for one ticker. Held positions get sell rules for their styles (and long-term adds);
    others get buy rules: funds long-term only, companies long-term and swing. Held funds are
    never told to sell on technicals - only to add on dips (unless they use the swing style)."""
    if len(df) < 2:
        return []
    if holding is not None:
        is_fund = holding.is_fund
        sells: list[Signal] = []
        if LONG_TERM in holding.styles and not is_fund:
            sells += long_term_sell(ticker, df, cfg.long_term)
        if SWING in holding.styles:
            sells += swing_sell(ticker, df, holding.avg_cost, cfg.swing)
        if sells:
            return sells
        return (
            long_term_buy(ticker, df, is_fund, cfg.long_term) if LONG_TERM in holding.styles else []
        )

    signals = long_term_buy(ticker, df, is_fund, cfg.long_term)
    if not is_fund:
        signals += swing_buy(ticker, df, cfg.swing)
    return signals


def apply_growth(
    signals: list[Signal], growth: dict[str, GrowthScore], rules: GrowthRules
) -> list[Signal]:
    """Attach growth scores to company BUY signals; long-term buys with weak growth become WATCH."""
    out = []
    for s in signals:
        g = growth.get(s.ticker)
        if s.action is Action.BUY and g is not None:
            s = replace(s, growth=g)
            if s.style == LONG_TERM and g.score < rules.min_score_for_buy:
                s = replace(s, action=Action.WATCH)
        out.append(s)
    return out


def concentration_signals(
    exposure: dict[str, float],
    prices: dict[str, float],
    rules: LongTermRules,
    sector_fund_weights: dict[str, float] | None = None,
) -> list[Signal]:
    out = []
    for name, pct in exposure.items():
        if name.endswith("(rest)") or pct <= rules.max_single_name_pct:
            continue
        out.append(
            Signal(
                name,
                Action.TRIM,
                PORTFOLIO,
                "concentration",
                f"Concentration: {pct:.1f}% of portfolio",
                f"Exposure incl. funds is above the {rules.max_single_name_pct:.0f}% limit",
                prices.get(name, 0.0),
            )
        )
    for fund, pct in (sector_fund_weights or {}).items():
        if pct > rules.max_sector_fund_pct:
            out.append(
                Signal(
                    fund,
                    Action.TRIM,
                    PORTFOLIO,
                    "sector_concentration",
                    f"Sector concentration: {pct:.1f}% of portfolio",
                    f"One sector fund is above the {rules.max_sector_fund_pct:.0f}% limit",
                    prices.get(fund, 0.0),
                )
            )
    return out
