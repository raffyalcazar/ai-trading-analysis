"""Telegram HTML message builders for the 30-minute check and the end-of-day report."""

from __future__ import annotations

import html
from dataclasses import dataclass, field
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd

from trading_analysis.fundamentals import GrowthScore
from trading_analysis.indicators import trend_label
from trading_analysis.news import Headline, TickerSentiment
from trading_analysis.portfolio import PortfolioSnapshot
from trading_analysis.signals import Action, Signal

CHUNK_LIMIT = 4000
ICONS = {Action.BUY: "🟢", Action.SELL: "🔴", Action.TRIM: "🟠", Action.WATCH: "👀"}
STYLE_NAMES = {"long_term": "Long-term", "swing": "Swing", "portfolio": "Portfolio"}
DISCLAIMER = (
    "<i>Not financial advice. Data and headlines from Yahoo Finance and may be delayed; "
    "news sentiment is scored by AI.</i>"
)


@dataclass(frozen=True)
class Block:
    lines: list[str]
    pre: bool = False

    def render(self) -> str:
        body = "\n".join(self.lines)
        return f"<pre>{body}</pre>" if self.pre else body


@dataclass(frozen=True)
class Candidate:
    ticker: str
    signals: list[Signal]
    growth: GrowthScore | None
    return_6m_pct: float | None


@dataclass(frozen=True)
class NewsView:
    scores: dict[str, TickerSentiment] = field(default_factory=dict)
    alerts: list[TickerSentiment] = field(default_factory=list)
    note: str | None = None
    note_threshold: float = 0.4

    def notable(self, ticker: str) -> TickerSentiment | None:
        s = self.scores.get(ticker)
        return s if s is not None and abs(s.score) >= self.note_threshold else None


def esc(text: object) -> str:
    return html.escape(str(text), quote=False)


def mood_icon(score: float) -> str:
    return "🟢" if score >= 0.2 else "🔴" if score <= -0.2 else "⚪"


def headline_link(h: Headline) -> str:
    title = esc(h.title)
    link = f'<a href="{html.escape(h.url, quote=True)}">{title}</a>' if h.url else title
    return f"{link} · {esc(h.publisher)}" if h.publisher else link


def news_item_lines(s: TickerSentiment) -> list[str]:
    lines = [f"{mood_icon(s.score)} <b>{esc(s.ticker)}</b> {s.label} ({s.score:+.1f})"]
    if s.headline is not None:
        lines.append(f"   {headline_link(s.headline)}")
    if s.reason:
        lines.append(f"   <i>{esc(s.reason)}</i>")
    return lines


def usd(value: float, signed: bool = False) -> str:
    sign = ("+" if value >= 0 else "-") if signed else ("-" if value < 0 else "")
    return f"{sign}${abs(value):,.2f}"


def pct(value: float) -> str:
    return f"{value:+.2f}%"


def _split_block(block: Block, limit: int) -> list[Block]:
    parts: list[Block] = []
    current: list[str] = []
    for line in block.lines:
        if current and len(Block([*current, line], block.pre).render()) > limit:
            parts.append(Block(current, block.pre))
            current = []
        current.append(line[: limit - 20])
    if current:
        parts.append(Block(current, block.pre))
    return parts


def render_chunks(blocks: list[Block], limit: int = CHUNK_LIMIT) -> list[str]:
    """Join blocks with blank lines into messages under Telegram's size limit, never splitting
    an HTML tag (long <pre> blocks are split by line and re-wrapped)."""
    pieces: list[Block] = []
    for block in blocks:
        if not block.lines:
            continue
        pieces += [block] if len(block.render()) <= limit else _split_block(block, limit)
    chunks: list[str] = []
    current = ""
    for piece in pieces:
        text = piece.render()
        if current and len(current) + 2 + len(text) > limit:
            chunks.append(current)
            current = text
        else:
            current = f"{current}\n\n{text}" if current else text
    if current:
        chunks.append(current)
    return chunks


def group_signals(signals: list[Signal]) -> list[list[Signal]]:
    """Group signals by (ticker, action), keeping first-seen order."""
    groups: dict[tuple[str, Action], list[Signal]] = {}
    for s in signals:
        groups.setdefault((s.ticker, s.action), []).append(s)
    return list(groups.values())


def signal_lines(group: list[Signal], news: NewsView | None = None) -> list[str]:
    first = group[0]
    styles = " + ".join(dict.fromkeys(STYLE_NAMES.get(s.style, s.style) for s in group))
    price = f" @ {usd(first.price)}" if first.price else ""
    lines = [
        f"{ICONS[first.action]} <b>{first.action.value} {esc(first.ticker)}</b>{price} · {styles}"
    ]
    for s in group:
        detail = esc(s.reason)
        if s.stop is not None:
            detail += f" · Stop {usd(s.stop)}"
        if s.target is not None:
            detail += f" · Target {usd(s.target)}"
        lines.append(f"   {esc(s.title)}")
        lines.append(f"   <i>{detail}</i>")
    growth = next((s.growth for s in group if s.growth is not None), None)
    if growth is not None:
        lines.append(f"   Growth {growth.score}/100 ({esc(growth.label)})")
    sentiment = news.notable(first.ticker) if news else None
    if sentiment is not None:
        lines.append(
            f"   📰 News: {sentiment.label} ({sentiment.score:+.1f})"
            f" · <i>{esc(sentiment.reason)}</i>"
        )
    return lines


def all_signal_lines(signals: list[Signal], news: NewsView | None = None) -> list[str]:
    lines: list[str] = []
    for group in group_signals(signals):
        lines += signal_lines(group, news)
    return lines


def _benchmarks_line(benchmarks: dict[str, tuple[float, float]]) -> str:
    parts = [
        f"{esc(t)} {usd(p)} ({pct((p / prev - 1) * 100)})" for t, (p, prev) in benchmarks.items()
    ]
    return " · ".join(parts)


def _portfolio_header(snap: PortfolioSnapshot) -> list[str]:
    return [
        f"<b>💼 Portfolio {usd(snap.total_value)}</b>",
        f"Today {usd(snap.day_change, True)} ({pct(snap.day_change_pct)})"
        f" · Total P&amp;L {usd(snap.total_pnl, True)} ({pct(snap.total_pnl_pct)})",
    ]


def build_intraday_message(
    now: datetime,
    display_tz: str,
    benchmarks: dict[str, tuple[float, float]],
    snapshot: PortfolioSnapshot,
    new_signals: list[Signal],
    active_signals: list[Signal],
    missing: list[str],
    news: NewsView | None = None,
) -> list[str]:
    news = news or NewsView()
    et = now.astimezone(ZoneInfo("America/New_York")).strftime("%H:%M ET")
    local = now.astimezone(ZoneInfo(display_tz)).strftime("%I:%M %p").lstrip("0")
    blocks = [
        Block([f"<b>📊 Market check</b> · {et} ({local} local)", _benchmarks_line(benchmarks)])
    ]

    if news.alerts:
        lines = ["<b>📰 News alerts</b>"]
        for s in news.alerts:
            lines += news_item_lines(s)
        blocks.append(Block(lines))

    if new_signals:
        blocks.append(Block(["<b>🔔 New signals</b>", *all_signal_lines(new_signals, news)]))
    else:
        blocks.append(Block(["No new buy/sell signals."]))

    blocks.append(Block(_portfolio_header(snapshot)))
    rows = [f"{'TICK':<6}{'PRICE':>9}{'DAY':>8}{'P&L':>8}"]
    for p in snapshot.positions:
        rows.append(
            f"{p.holding.ticker:<6}{p.price:>9.2f}{p.day_change_pct:>+7.1f}%{p.pnl_pct:>+7.1f}%"
        )
    blocks.append(Block([esc(r) for r in rows], pre=True))

    moods = [
        f"{esc(p.holding.ticker)} {mood_icon(s.score)}{s.score:+.1f}"
        for p in snapshot.positions
        if (s := news.notable(p.holding.ticker)) is not None
    ]
    if moods:
        blocks.append(Block([f"📰 Holdings news: {' · '.join(moods)}"]))

    new_keys = {n.key for n in new_signals}
    repeat = [s for s in active_signals if s.key not in new_keys]
    if repeat:
        items = ", ".join(f"{g[0].action.value} {esc(g[0].ticker)}" for g in group_signals(repeat))
        blocks.append(Block([f"<i>Still active (already alerted): {items}</i>"]))
    if missing:
        blocks.append(Block([f"⚠️ No data: {esc(', '.join(missing))}"]))
    if news.note:
        blocks.append(Block([f"<i>{esc(news.note)}</i>"]))
    return render_chunks(blocks)


def technical_row(ticker: str, df: pd.DataFrame) -> str:
    row = df.iloc[-1]
    prev_close = df["close"].iloc[-2]

    def gap(col: str) -> str:
        return (
            f"{(row['close'] / row[col] - 1) * 100:>+6.1f}" if pd.notna(row[col]) else f"{'n/a':>6}"
        )

    rsi = f"{row['rsi']:>4.0f}" if pd.notna(row["rsi"]) else f"{'n/a':>4}"
    day = (row["close"] / prev_close - 1) * 100
    trend = {"Uptrend": "Up", "Downtrend": "Down", "Mixed": "Mix"}.get(trend_label(row), "n/a")
    return f"{ticker:<6}{row['close']:>8.2f}{day:>+6.1f}{rsi}{gap('sma50')}{gap('sma200')} {trend}"


def build_eod_message(
    session_day: date,
    benchmarks: dict[str, tuple[float, float]],
    snapshot: PortfolioSnapshot,
    exposure: dict[str, float],
    indicators: dict[str, pd.DataFrame],
    held: list[str],
    watchlist: list[str],
    signals: list[Signal],
    candidates: list[Candidate],
    alerts_today: list[str],
    ai_summary: str | None,
    ai_enabled: bool,
    missing: list[str],
    news: NewsView | None = None,
) -> list[str]:
    news = news or NewsView()
    blocks = [
        Block(
            [
                f"<b>📈 End-of-day report</b> · {session_day:%a %d %b %Y}",
                _benchmarks_line(benchmarks),
            ]
        )
    ]

    if ai_summary:
        blocks.append(Block(["<b>🤖 AI summary</b>", esc(ai_summary)]))
    elif ai_enabled:
        blocks.append(Block(["<i>🤖 AI summary unavailable today (Gemini request failed).</i>"]))

    blocks.append(Block([*_portfolio_header(snapshot), f"Invested {usd(snapshot.total_cost)}"]))
    rows = [f"{'TICK':<6}{'VALUE':>10}{'WT':>5}{'DAY':>7}{'P&L':>7}"]
    for p in snapshot.positions:
        rows.append(
            f"{p.holding.ticker:<6}{p.value:>10,.2f}{p.weight_pct:>4.0f}%"
            f"{p.day_change_pct:>+6.1f}%{p.pnl_pct:>+6.1f}%"
        )
    blocks.append(Block([esc(r) for r in rows], pre=True))

    if exposure:
        exp_rows = [f"{name:<14}{value:>6.1f}%" for name, value in list(exposure.items())[:10]]
        blocks.append(Block(["<b>🧩 Exposure incl. funds</b>"]))
        blocks.append(Block([esc(r) for r in exp_rows], pre=True))

    header = f"{'TICK':<6}{'PRICE':>8}{'DAY':>6}{'RSI':>4}{'v50%':>6}{'v200%':>6} TREND"
    for title, tickers in (("📐 Holdings", held), ("👁 Watchlist", watchlist)):
        rows = [technical_row(t, indicators[t]) for t in tickers if t in indicators]
        if rows:
            blocks.append(Block([f"<b>{title} technicals</b>"]))
            blocks.append(Block([esc(r) for r in [header, *rows]], pre=True))

    lines = ["<b>🚦 Signals at the close</b>"]
    if signals:
        lines += all_signal_lines(signals, news)
    else:
        lines.append("No buy/sell signals for holdings or watchlist.")
    blocks.append(Block(lines))

    held_news = [news.scores[t] for t in held if t in news.scores]
    watch_news = [s for t in watchlist if (s := news.notable(t)) is not None]
    if held_news or watch_news:
        lines = ["<b>📰 News sentiment</b>"]
        for s in held_news + watch_news:
            lines += news_item_lines(s)
        blocks.append(Block(lines))

    if candidates:
        lines = ["<b>🔎 New candidates (S&amp;P 500 scan)</b>"]
        for c in candidates:
            g = f"Growth {c.growth.score}/100 ({esc(c.growth.label)})" if c.growth else "Growth n/a"
            r6 = f" · 6m {c.return_6m_pct:+.0f}%" if c.return_6m_pct is not None else ""
            setups = "; ".join(esc(s.title) for s in c.signals)
            first = c.signals[0]
            lines.append(
                f"{ICONS[first.action]} <b>{esc(c.ticker)}</b> {usd(first.price)} · {g}{r6}"
            )
            lines.append(f"   {setups}")
            if c.growth and c.growth.notes:
                lines.append(f"   <i>{esc(', '.join(c.growth.notes))}</i>")
            sentiment = news.scores.get(c.ticker)
            if sentiment is not None:
                lines.append(
                    f"   📰 {sentiment.label} ({sentiment.score:+.1f}) · "
                    f"<i>{esc(sentiment.reason)}</i>"
                )
        blocks.append(Block(lines))

    if alerts_today:
        blocks.append(
            Block(["<b>📬 Alerts sent today</b>", *[f"• {esc(a)}" for a in alerts_today]])
        )
    if missing:
        blocks.append(Block([f"⚠️ No data: {esc(', '.join(missing))}"]))
    if news.note:
        blocks.append(Block([f"<i>{esc(news.note)}</i>"]))
    blocks.append(Block([DISCLAIMER]))
    return render_chunks(blocks)
