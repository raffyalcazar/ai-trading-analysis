"""News sentiment: Yahoo Finance headlines (via yfinance) scored by Gemini in one batched call.

Quota safety: headlines that did not change since the last run are not re-scored, calls are
capped per Pacific-time day (when Gemini quotas reset), and after a quota error scoring drops
to at most once an hour for a few days.
"""

from __future__ import annotations

import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import yfinance as yf

from trading_analysis.config import NewsConfig
from trading_analysis.gemini import generate

logger = logging.getLogger(__name__)

PACIFIC = ZoneInfo("America/Los_Angeles")
HOURLY_SPACING = timedelta(minutes=55)
SUMMARY_CHARS = 300

PROMPT = """You rate news sentiment for stock investors.
For each ticker you get recent headlines (id, age in hours, publisher, title, summary).
Only use headlines that are mainly about that company. For funds (fund: true), news about the
fund's sector or the overall market also counts. Ignore stories mainly about other companies.
Score the likely impact on the share price from -1 (very bearish) to +1 (very bullish);
use 0 when the news is neutral or no headline is relevant.
Return JSON only, exactly in this shape, with every ticker once:
{{"results": [{{"ticker": "XYZ", "score": 0.0, "key_id": "h1 or null", "reason": "max 15 words"}}]}}

TICKERS:
{data}
"""


@dataclass(frozen=True)
class Headline:
    id: str
    title: str
    summary: str
    publisher: str
    published: datetime
    url: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "summary": self.summary,
            "publisher": self.publisher,
            "published": self.published.isoformat(),
            "url": self.url,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Headline:
        return cls(
            d["id"], d["title"], d["summary"], d["publisher"],
            datetime.fromisoformat(d["published"]), d["url"],
        )  # fmt: skip


@dataclass(frozen=True)
class TickerSentiment:
    ticker: str
    score: float
    reason: str
    headline: Headline | None

    @property
    def label(self) -> str:
        return sentiment_label(self.score)

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": self.score,
            "reason": self.reason,
            "headline": self.headline.to_dict() if self.headline else None,
        }

    @classmethod
    def from_dict(cls, ticker: str, d: dict[str, Any]) -> TickerSentiment:
        headline = Headline.from_dict(d["headline"]) if d.get("headline") else None
        return cls(ticker, float(d["score"]), str(d["reason"]), headline)


def sentiment_label(score: float) -> str:
    if score >= 0.6:
        return "Very bullish"
    if score >= 0.2:
        return "Bullish"
    if score <= -0.6:
        return "Very bearish"
    if score <= -0.2:
        return "Bearish"
    return "Neutral"


def parse_headlines(
    items: list[dict[str, Any]], now: datetime, max_age_hours: float, limit: int
) -> list[Headline]:
    """Convert yfinance `Ticker.news` items, newest first, dropping old or malformed ones."""
    out = []
    for item in items:
        c = item.get("content") or item
        try:
            published = datetime.fromisoformat(str(c["pubDate"]).replace("Z", "+00:00"))
            title = str(c["title"]).strip()
        except (KeyError, ValueError):
            continue
        if not title or now - published > timedelta(hours=max_age_hours):
            continue
        url = (c.get("canonicalUrl") or {}).get("url") or (c.get("clickThroughUrl") or {}).get(
            "url"
        )
        out.append(
            Headline(
                id=str(c.get("id") or item.get("id") or title),
                title=title,
                summary=str(c.get("summary") or "")[:SUMMARY_CHARS],
                publisher=str((c.get("provider") or {}).get("displayName") or ""),
                published=published,
                url=url,
            )
        )
    out.sort(key=lambda h: h.published, reverse=True)
    return out[:limit]


def fetch_headlines(
    tickers: list[str], now: datetime, cfg: NewsConfig
) -> dict[str, list[Headline] | None]:
    """Headlines per ticker; None when the fetch failed (so cached scores are kept)."""

    def one(ticker: str) -> tuple[str, list[Headline] | None]:
        try:
            items = yf.Ticker(ticker).news or []
        except Exception as exc:  # yfinance raises assorted network errors
            logger.warning("News fetch failed for %s: %s", ticker, exc)
            return ticker, None
        return ticker, parse_headlines(items, now, cfg.max_age_hours, cfg.headlines_per_ticker)

    with ThreadPoolExecutor(max_workers=8) as pool:
        return dict(pool.map(one, tickers))


def build_prompt(
    news: dict[str, list[Headline]], funds: set[str], now: datetime
) -> tuple[str, dict[str, dict[str, Headline]]]:
    """Prompt plus a per-ticker map of the short ids (h1, h2, ...) used in it."""
    data = []
    id_maps: dict[str, dict[str, Headline]] = {}
    for ticker, headlines in news.items():
        ids = {f"h{i}": h for i, h in enumerate(headlines, start=1)}
        id_maps[ticker] = ids
        data.append(
            {
                "ticker": ticker,
                "fund": ticker in funds,
                "headlines": [
                    {
                        "id": hid,
                        "age_h": round((now - h.published).total_seconds() / 3600, 1),
                        "publisher": h.publisher,
                        "title": h.title,
                        "summary": h.summary,
                    }
                    for hid, h in ids.items()
                ],
            }
        )
    return PROMPT.format(data=json.dumps(data, indent=1)), id_maps


def parse_response(
    text: str, id_maps: dict[str, dict[str, Headline]]
) -> dict[str, TickerSentiment]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        results = json.loads(cleaned)["results"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ValueError(f"Unexpected Gemini sentiment response: {text[:200]}") from exc
    out = {}
    for r in results:
        ticker = str(r.get("ticker", "")).upper()
        if ticker not in id_maps:
            continue
        try:
            score = max(-1.0, min(1.0, float(r.get("score", 0))))
        except (TypeError, ValueError):
            continue
        headline = id_maps[ticker].get(str(r.get("key_id")))
        out[ticker] = TickerSentiment(ticker, score, str(r.get("reason") or "")[:200], headline)
    return out


def empty_news_state() -> dict[str, Any]:
    return {"scores": {}, "alerted": {}, "calls": {}, "last_call": None, "quota_error_at": None}


def pacific_day(now: datetime) -> str:
    return now.astimezone(PACIFIC).date().isoformat()


def hourly_mode(ns: dict[str, Any], now: datetime, cfg: NewsConfig) -> bool:
    err = ns.get("quota_error_at")
    window = timedelta(days=cfg.hourly_after_quota_error_days)
    return bool(err) and now - datetime.fromisoformat(err) < window


def call_allowed(
    ns: dict[str, Any], now: datetime, cfg: NewsConfig, ignore_spacing: bool
) -> str | None:
    """None if a Gemini call is allowed now, otherwise the reason it is not."""
    if ns["calls"].get(pacific_day(now), 0) >= cfg.daily_call_budget:
        return f"daily news budget ({cfg.daily_call_budget} calls) used"
    last = ns.get("last_call")
    if (
        not ignore_spacing
        and last
        and hourly_mode(ns, now, cfg)
        and now - datetime.fromisoformat(last) < HOURLY_SPACING
    ):
        return "hourly mode after a Gemini quota error"
    return None


def record_call(ns: dict[str, Any], now: datetime, quota_error: bool) -> None:
    day = pacific_day(now)
    ns["calls"] = {day: ns["calls"].get(day, 0) + 1}
    ns["last_call"] = now.isoformat()
    if quota_error:
        ns["quota_error_at"] = now.isoformat()


@dataclass(frozen=True)
class SentimentUpdate:
    scores: dict[str, TickerSentiment]
    note: str | None


def update_sentiment(
    api_key: str | None,
    cfg: NewsConfig,
    ns: dict[str, Any],
    tickers: list[str],
    funds: set[str],
    now: datetime,
    *,
    ignore_spacing: bool = False,
) -> SentimentUpdate:
    """Refresh sentiment for tickers whose headlines changed; return cached scores for all."""
    if not cfg.enabled:
        return SentimentUpdate({}, None)
    if not api_key:
        return SentimentUpdate({}, "News sentiment is off: add the GEMINI_API_KEY secret.")

    news = fetch_headlines(tickers, now, cfg)
    cache: dict[str, Any] = ns["scores"]
    changed = {}
    for ticker, headlines in news.items():
        if headlines is None:
            continue
        ids = sorted(h.id for h in headlines)
        if not headlines:
            cache[ticker] = {"ids": [], "result": None}
        elif cache.get(ticker, {}).get("ids") != ids:
            changed[ticker] = headlines

    note = None
    if changed:
        blocked = call_allowed(ns, now, cfg, ignore_spacing)
        if blocked:
            note = f"News scores may be stale: {blocked}."
        else:
            prompt, id_maps = build_prompt(changed, funds, now)
            result = generate(api_key, cfg.model, prompt, json_output=True, temperature=0.1)
            record_call(ns, now, result.quota_exhausted)
            if result.quota_exhausted:
                note = (
                    "Gemini quota reached: news is now scored at most hourly for "
                    f"{cfg.hourly_after_quota_error_days} days."
                )
            else:
                try:
                    scored = parse_response(result.text or "", id_maps)
                except ValueError as exc:
                    logger.warning("%s", exc)
                    note = "News sentiment unavailable this run (Gemini request failed)."
                else:
                    for ticker, headlines in changed.items():
                        s = scored.get(ticker)
                        cache[ticker] = {
                            "ids": sorted(h.id for h in headlines),
                            "result": s.to_dict() if s else None,
                            "at": now.isoformat(),
                        }
    if note is None and hourly_mode(ns, now, cfg):
        note = "News is scored hourly for now (recent Gemini quota error)."

    scores = {
        t: TickerSentiment.from_dict(t, cache[t]["result"])
        for t in tickers
        if cache.get(t, {}).get("result")
    }
    return SentimentUpdate(scores, note)


def select_news_alerts(
    scores: dict[str, TickerSentiment],
    alert_tickers: list[str],
    ns: dict[str, Any],
    now: datetime,
    threshold: float,
) -> list[TickerSentiment]:
    """Strong news on the given tickers, once per story (keyed by the key headline)."""
    alerts = []
    for ticker in alert_tickers:
        s = scores.get(ticker)
        if s is None or s.headline is None or abs(s.score) < threshold:
            continue
        key = f"{ticker}:{s.headline.id}"
        if key not in ns["alerted"]:
            ns["alerted"][key] = now.isoformat()
            alerts.append(s)
    return alerts


def prune_news(ns: dict[str, Any], now: datetime, keep_days: int) -> None:
    cutoff = now - timedelta(days=keep_days)
    ns["alerted"] = {k: v for k, v in ns["alerted"].items() if datetime.fromisoformat(v) >= cutoff}
