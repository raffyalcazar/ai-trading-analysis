"""Command-line entry point: `trading-analysis intraday` and `trading-analysis eod`."""

from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from trading_analysis import market_data
from trading_analysis.ai_summary import generate_summary
from trading_analysis.config import Settings, StrategyConfig, load_strategy
from trading_analysis.fundamentals import GrowthScore, score_growth
from trading_analysis.indicators import compute_indicators, trend_label
from trading_analysis.market_clock import (
    Session,
    intraday_session,
    last_closed_session,
    session_for,
)
from trading_analysis.news import (
    SentimentUpdate,
    TickerSentiment,
    select_news_alerts,
    update_sentiment,
)
from trading_analysis.portfolio import (
    Holding,
    PortfolioSnapshot,
    build_snapshot,
    look_through_exposure,
    parse_portfolio,
)
from trading_analysis.reports import (
    Candidate,
    NewsView,
    build_eod_message,
    build_intraday_message,
)
from trading_analysis.signals import (
    Action,
    Signal,
    apply_growth,
    concentration_signals,
    evaluate_ticker,
)
from trading_analysis.state import (
    load_state,
    prune,
    record_daily_alerts,
    record_daily_news,
    save_state,
    select_new_alerts,
)
from trading_analysis.telegram import TelegramClient

logger = logging.getLogger("trading_analysis")

DEFAULT_CONFIG = Path("config/strategy.yaml")
DEFAULT_PORTFOLIO = Path("config/portfolio.yaml")
DEFAULT_STATE = Path(".state/state.json")


@dataclass
class Analysis:
    indicators: dict[str, pd.DataFrame]
    quotes: dict[str, tuple[float, float]]
    snapshot: PortfolioSnapshot
    exposure: dict[str, float]
    signals: list[Signal]
    held: list[str]
    watchlist: list[str]
    funds: set[str]
    missing: list[str]


def load_holdings(path: Path, settings: Settings) -> list[Holding]:
    if path.exists():
        return parse_portfolio(path.read_text(encoding="utf-8"))
    if settings.portfolio_yaml:
        return parse_portfolio(settings.portfolio_yaml)
    raise SystemExit(f"No portfolio: create {path} or set the PORTFOLIO_YAML environment variable")


def refresh_growth(
    tickers: list[str], cfg: StrategyConfig, state: dict[str, Any], today: date, max_age_days: int
) -> dict[str, GrowthScore]:
    cache: dict[str, Any] = state["growth"]
    scores: dict[str, GrowthScore] = {}
    for ticker in tickers:
        entry = cache.get(ticker)
        fresh = entry and (today - date.fromisoformat(entry["date"])).days < max_age_days
        if not fresh:
            score = score_growth(market_data.fetch_info(ticker), cfg.growth)
            entry = {"date": today.isoformat(), "score": score.to_dict() if score else None}
            cache[ticker] = entry
        if entry["score"]:
            scores[ticker] = GrowthScore.from_dict(entry["score"])
    return scores


def analyse(
    cfg: StrategyConfig,
    holdings: list[Holding],
    state: dict[str, Any],
    session_fraction: float,
    today: date,
    growth_max_age_days: int,
    as_of: date | None = None,
) -> Analysis:
    held = [h.ticker for h in holdings]
    watch_funds = [t for t in cfg.watchlist.funds if t not in held]
    watch_stocks = [t for t in cfg.watchlist.stocks if t not in held and t not in watch_funds]
    wanted = [*held, *watch_funds, *watch_stocks, *cfg.alerts.benchmarks]

    history = market_data.trim_to(market_data.download_history(wanted), as_of)
    indicators: dict[str, pd.DataFrame] = {}
    for ticker, bars in history.items():
        try:
            indicators[ticker] = compute_indicators(bars, session_fraction)
        except ValueError as exc:
            logger.warning("Skipping %s: %s", ticker, exc)
    quotes = market_data.latest_quotes(history)
    missing = [t for t in dict.fromkeys(wanted) if t not in indicators]

    snapshot = build_snapshot(holdings, quotes)
    if not snapshot.positions:
        raise RuntimeError("No market data for any holding (Yahoo Finance unreachable?)")
    exposure = look_through_exposure(snapshot)

    companies = [h.ticker for h in holdings if not h.is_fund] + watch_stocks
    growth = refresh_growth(companies, cfg, state, today, growth_max_age_days)

    signals: list[Signal] = []
    for h in holdings:
        if h.ticker in indicators:
            signals += evaluate_ticker(h.ticker, indicators[h.ticker], cfg, holding=h)
    for t in watch_funds + watch_stocks:
        if t in indicators:
            signals += evaluate_ticker(t, indicators[t], cfg, is_fund=t in watch_funds)
    signals = apply_growth(signals, growth, cfg.growth)
    sector_funds = {
        p.holding.ticker: p.weight_pct
        for p in snapshot.positions
        if p.holding.is_fund and p.holding.fund_type == "sector"
    }
    signals += concentration_signals(
        exposure, {t: q[0] for t, q in quotes.items()}, cfg.long_term, sector_funds
    )
    funds = {h.ticker for h in holdings if h.is_fund} | set(watch_funds)
    return Analysis(
        indicators,
        quotes,
        snapshot,
        exposure,
        signals,
        held,
        watch_funds + watch_stocks,
        funds,
        missing,
    )


def refresh_news(
    cfg: StrategyConfig,
    settings: Settings,
    state: dict[str, Any],
    tickers: list[str],
    funds: set[str],
    now: datetime,
    *,
    ignore_spacing: bool = False,
) -> SentimentUpdate:
    return update_sentiment(
        settings.gemini_api_key,
        cfg.news,
        state["news"],
        list(dict.fromkeys(tickers)),
        funds,
        now,
        ignore_spacing=ignore_spacing,
    )


def benchmarks(cfg: StrategyConfig, quotes: dict[str, tuple[float, float]]):
    return {t: quotes[t] for t in cfg.alerts.benchmarks if t in quotes}


def deliver(chunks: list[str], settings: Settings, *, silent: bool, dry_run: bool) -> None:
    if dry_run:
        for chunk in chunks:
            print(chunk)
            print("-" * 40)
        return
    if not (settings.telegram_bot_token and settings.telegram_chat_id):
        raise SystemExit("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be set (or use --dry-run)")
    client = TelegramClient(settings.telegram_bot_token, settings.telegram_chat_id)
    if not client.send_all(chunks, silent=silent):
        raise RuntimeError("Failed to deliver Telegram message")


def run_intraday(args: argparse.Namespace, cfg: StrategyConfig, settings: Settings) -> int:
    now = datetime.now(UTC)
    session = intraday_session(now)
    if session is None:
        if not args.force:
            logger.info("US market is not open now; nothing to do")
            return 0
        session = session_for(now.date())
    fraction = session.fraction_elapsed(now) if session else 1.0

    state = load_state(args.state)
    holdings = load_holdings(args.portfolio, settings)
    today = session.day if session else now.date()
    result = analyse(cfg, holdings, state, fraction, today, cfg.growth.cache_days)

    new = select_new_alerts(result.signals, state, now, cfg.alerts.cooldown_hours)
    record_daily_alerts(state, today.isoformat(), new)

    news = refresh_news(cfg, settings, state, result.held + result.watchlist, result.funds, now)
    alert_tickers = result.held + (result.watchlist if cfg.news.alert_watchlist else [])
    news_alerts = select_news_alerts(
        news.scores, alert_tickers, state["news"], now, cfg.news.alert_threshold
    )
    record_daily_news(state, today.isoformat(), news_alerts)

    loud = bool(news_alerts) or any(s.action is not Action.WATCH for s in new)
    chunks = build_intraday_message(
        now,
        cfg.alerts.display_timezone,
        benchmarks(cfg, result.quotes),
        result.snapshot,
        new,
        result.signals,
        result.missing,
        NewsView(news.scores, news_alerts, news.note, cfg.news.note_threshold),
    )
    deliver(chunks, settings, silent=not loud, dry_run=args.dry_run)
    if not args.dry_run:
        prune(state, now)
        save_state(args.state, state)
    logger.info(
        "Intraday check done: %d signals, %d new, %d news alerts",
        len(result.signals),
        len(new),
        len(news_alerts),
    )
    return 0


def scan_universe(cfg: StrategyConfig, exclude: set[str], as_of: date) -> list[Candidate]:
    universe = market_data.load_sp500_tickers() if cfg.scan.include_sp500 else []
    universe = [t for t in dict.fromkeys([*universe, *cfg.scan.extra_tickers]) if t not in exclude]
    if not universe:
        return []
    logger.info("Scanning %d tickers", len(universe))
    history = market_data.trim_to(market_data.download_history(universe), as_of)

    shortlist: list[tuple[str, pd.DataFrame, list[Signal]]] = []
    for ticker, bars in history.items():
        try:
            df = compute_indicators(bars)
        except ValueError:
            continue
        buys = [s for s in evaluate_ticker(ticker, df, cfg) if s.action is Action.BUY]
        if buys:
            shortlist.append((ticker, df, buys))

    def six_month(df: pd.DataFrame) -> float:
        value = df["return_6m_pct"].iloc[-1]
        return float(value) if pd.notna(value) else float("-inf")

    shortlist.sort(key=lambda item: six_month(item[1]), reverse=True)
    candidates: list[Candidate] = []
    for ticker, df, buys in shortlist[: cfg.scan.fundamentals_top_n]:
        growth = score_growth(market_data.fetch_info(ticker), cfg.growth)
        if growth is None or growth.score < cfg.growth.min_score_for_buy:
            continue
        r6 = six_month(df)
        candidates.append(
            Candidate(
                ticker,
                apply_growth(buys, {ticker: growth}, cfg.growth),
                growth,
                r6 if r6 != float("-inf") else None,
            )
        )
    candidates.sort(key=lambda c: (c.growth.score, c.return_6m_pct or 0), reverse=True)
    return candidates[: cfg.scan.max_candidates]


def ai_payload(
    session_day: date,
    result: Analysis,
    candidates: list[Candidate],
    cfg: StrategyConfig,
    news: dict[str, TickerSentiment],
) -> dict:
    """Percentages, signals and public headlines only - no share counts or dollar values."""

    def ticker_view(t: str) -> dict[str, Any]:
        row = result.indicators[t].iloc[-1]
        return {
            "trend": trend_label(row),
            "rsi": round(float(row["rsi"]), 1) if pd.notna(row["rsi"]) else None,
            "off_52w_high_pct": round(float(row["drawdown_52w_pct"]), 1)
            if pd.notna(row["drawdown_52w_pct"])
            else None,
        }

    return {
        "date": session_day.isoformat(),
        "benchmarks_day_pct": {
            t: round((p / prev - 1) * 100, 2)
            for t, (p, prev) in benchmarks(cfg, result.quotes).items()
        },
        "portfolio": {
            "day_pct": round(result.snapshot.day_change_pct, 2),
            "total_pnl_pct": round(result.snapshot.total_pnl_pct, 2),
            "positions": [
                {
                    "ticker": p.holding.ticker,
                    "is_fund": p.holding.is_fund,
                    "weight_pct": round(p.weight_pct, 1),
                    "day_pct": round(p.day_change_pct, 2),
                    "pnl_pct": round(p.pnl_pct, 1),
                    **ticker_view(p.holding.ticker),
                }
                for p in result.snapshot.positions
                if p.holding.ticker in result.indicators
            ],
        },
        "exposure_incl_funds_pct": {k: round(v, 1) for k, v in list(result.exposure.items())[:8]},
        "signals": [
            {
                "ticker": s.ticker,
                "action": s.action.value,
                "style": s.style,
                "setup": s.title,
                "detail": s.reason,
            }
            for s in result.signals
        ],
        "scan_candidates": [
            {
                "ticker": c.ticker,
                "growth_score": c.growth.score if c.growth else None,
                "growth_notes": c.growth.notes if c.growth else [],
                "setups": [s.title for s in c.signals],
                "return_6m_pct": c.return_6m_pct,
            }
            for c in candidates
        ],
        "news_sentiment": {
            t: {
                "score": s.score,
                "label": s.label,
                "headline": s.headline.title if s.headline else None,
                "reason": s.reason,
            }
            for t, s in news.items()
        },
    }


def run_eod(args: argparse.Namespace, cfg: StrategyConfig, settings: Settings) -> int:
    now = datetime.now(UTC)
    session: Session | None = last_closed_session(now)
    if session is None:
        if not args.force:
            logger.info("No US session closed in the last 12 hours; nothing to do")
            return 0
        session = last_closed_session(now, max_age=timedelta(days=7))
        if session is None:
            raise RuntimeError("Could not find a recent US trading session")

    state = load_state(args.state)
    if state["eod_sent"] == session.day.isoformat() and not args.force:
        logger.info("End-of-day report for %s already sent", session.day)
        return 0

    holdings = load_holdings(args.portfolio, settings)
    result = analyse(
        cfg, holdings, state, 1.0, session.day, growth_max_age_days=1, as_of=session.day
    )

    candidates: list[Candidate] = []
    if cfg.scan.enabled and not args.no_scan:
        candidates = scan_universe(
            cfg, exclude={*result.held, *result.watchlist}, as_of=session.day
        )

    news = refresh_news(
        cfg,
        settings,
        state,
        result.held + result.watchlist + [c.ticker for c in candidates],
        result.funds,
        now,
        ignore_spacing=True,
    )

    ai_enabled = bool(settings.gemini_api_key) and not args.no_ai
    summary = None
    if ai_enabled:
        summary = generate_summary(
            settings.gemini_api_key,
            settings.gemini_model,
            ai_payload(session.day, result, candidates, cfg, news.scores),
        )

    chunks = build_eod_message(
        session.day,
        benchmarks(cfg, result.quotes),
        result.snapshot,
        result.exposure,
        result.indicators,
        result.held,
        result.watchlist,
        result.signals,
        candidates,
        state["daily_alerts"].get(session.day.isoformat(), []),
        summary,
        ai_enabled,
        result.missing,
        NewsView(news.scores, [], news.note, cfg.news.note_threshold),
    )
    deliver(chunks, settings, silent=False, dry_run=args.dry_run)
    if not args.dry_run:
        state["eod_sent"] = session.day.isoformat()
        prune(state, now)
        save_state(args.state, state)
    logger.info("End-of-day report done for %s (%d candidates)", session.day, len(candidates))
    return 0


def notify_failure(settings: Settings, mode: str, exc: BaseException) -> None:
    if not (settings.telegram_bot_token and settings.telegram_chat_id):
        return
    text = (
        f"⚠️ trading-analysis {mode} run failed: {type(exc).__name__}. Check the GitHub Actions log."
    )
    TelegramClient(settings.telegram_bot_token, settings.telegram_chat_id).send(text, as_html=False)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="trading-analysis", description=__doc__)
    parser.add_argument("mode", choices=["intraday", "eod"])
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument(
        "--portfolio",
        type=Path,
        default=DEFAULT_PORTFOLIO,
        help="Portfolio YAML file; falls back to the PORTFOLIO_YAML env var",
    )
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print messages instead of sending them; do not save state",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Run even outside market hours / if today's report was already sent",
    )
    parser.add_argument("--no-scan", action="store_true", help="eod: skip the S&P 500 scan")
    parser.add_argument("--no-ai", action="store_true", help="eod: skip the Gemini summary")
    return parser


def main(argv: list[str] | None = None) -> int:
    # Windows consoles default to cp1252, which cannot print the emoji used in dry runs.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()
    cfg = load_strategy(args.config)
    try:
        if args.mode == "intraday":
            return run_intraday(args, cfg, settings)
        return run_eod(args, cfg, settings)
    except SystemExit:
        raise
    except Exception as exc:
        logger.exception("Run failed")
        if not args.dry_run:
            notify_failure(settings, args.mode, exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
