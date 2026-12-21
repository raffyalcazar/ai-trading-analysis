from datetime import UTC, datetime, timedelta

import pytest

from trading_analysis import news
from trading_analysis.config import NewsConfig
from trading_analysis.gemini import GeminiResult
from trading_analysis.news import (
    Headline,
    TickerSentiment,
    build_prompt,
    empty_news_state,
    parse_headlines,
    parse_response,
    select_news_alerts,
    update_sentiment,
)
from trading_analysis.reports import NewsView, signal_lines
from trading_analysis.signals import Action, Signal

NOW = datetime(2026, 12, 21, 18, 0, tzinfo=UTC)
CFG = NewsConfig(daily_call_budget=3)


def headline(hid: str, hours_ago: float = 1) -> Headline:
    return Headline(hid, f"Title {hid}", "", "Reuters", NOW - timedelta(hours=hours_ago), None)


def item(hid: str, hours_ago: float, title: str = "T") -> dict:
    pub = (NOW - timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "content": {
            "id": hid,
            "title": title,
            "summary": "s",
            "pubDate": pub,
            "provider": {"displayName": "Reuters"},
            "canonicalUrl": {"url": f"https://x/{hid}"},
        }
    }


def test_parse_headlines_drops_old_and_malformed_items_newest_first():
    items = [item("a", 5), item("b", 60), {"content": {"title": "no date"}}, item("c", 1)]
    parsed = parse_headlines(items, NOW, max_age_hours=48, limit=6)
    assert [h.id for h in parsed] == ["c", "a"]
    assert parsed[0].url == "https://x/c"


def test_parse_response_maps_ids_clamps_scores_and_ignores_unknown_tickers():
    _, id_maps = build_prompt({"LLY": [headline("x1"), headline("x2")]}, set(), NOW)
    text = (
        '```json\n{"results": [{"ticker": "lly", "score": 3, "key_id": "h2", "reason": "FDA"},'
        ' {"ticker": "ZZZ", "score": 1}]}\n```'
    )
    result = parse_response(text, id_maps)
    assert list(result) == ["LLY"]
    assert result["LLY"].score == 1.0
    assert result["LLY"].headline.id == "x2"
    with pytest.raises(ValueError):
        parse_response("not json", id_maps)


@pytest.fixture
def fake_api(monkeypatch):
    """Controls the headlines Yahoo returns and records Gemini calls."""
    state = {"headlines": {"LLY": [headline("x1")]}, "calls": 0, "quota": False}

    def fake_fetch(tickers, now, cfg):
        return {t: state["headlines"].get(t, []) for t in tickers}

    def fake_generate(api_key, model, prompt, **kwargs):
        state["calls"] += 1
        if state["quota"]:
            return GeminiResult(None, quota_exhausted=True)
        return GeminiResult('{"results": [{"ticker": "LLY", "score": -0.7, "key_id": "h1"}]}')

    monkeypatch.setattr(news, "fetch_headlines", fake_fetch)
    monkeypatch.setattr(news, "generate", fake_generate)
    return state


def test_unchanged_headlines_are_not_rescored(fake_api):
    ns = empty_news_state()
    first = update_sentiment("KEY", CFG, ns, ["LLY"], set(), NOW)
    assert first.scores["LLY"].score == -0.7
    again = update_sentiment("KEY", CFG, ns, ["LLY"], set(), NOW + timedelta(minutes=30))
    assert fake_api["calls"] == 1
    assert again.scores["LLY"].score == -0.7


def test_daily_budget_is_never_exceeded(fake_api):
    ns = empty_news_state()
    for i in range(6):
        fake_api["headlines"]["LLY"] = [headline(f"n{i}")]
        update_sentiment("KEY", CFG, ns, ["LLY"], set(), NOW + timedelta(minutes=30 * i))
    assert fake_api["calls"] == CFG.daily_call_budget


def test_quota_error_switches_to_hourly(fake_api):
    ns = empty_news_state()
    fake_api["quota"] = True
    update = update_sentiment("KEY", CFG, ns, ["LLY"], set(), NOW)
    assert "quota" in update.note
    fake_api["quota"] = False

    fake_api["headlines"]["LLY"] = [headline("n2")]
    update = update_sentiment("KEY", CFG, ns, ["LLY"], set(), NOW + timedelta(minutes=30))
    assert fake_api["calls"] == 1  # skipped: within the hour
    assert "stale" in update.note

    update_sentiment("KEY", CFG, ns, ["LLY"], set(), NOW + timedelta(minutes=60))
    assert fake_api["calls"] == 2


def test_failed_news_fetch_keeps_cached_score(fake_api, monkeypatch):
    ns = empty_news_state()
    update_sentiment("KEY", CFG, ns, ["LLY"], set(), NOW)
    monkeypatch.setattr(news, "fetch_headlines", lambda tickers, now, cfg: {"LLY": None})
    assert update_sentiment("KEY", CFG, ns, ["LLY"], set(), NOW).scores["LLY"].score == -0.7


def test_news_alerts_fire_once_per_story_and_respect_threshold():
    ns = empty_news_state()
    strong = TickerSentiment("LLY", -0.8, "recall", headline("x1"))
    mild = TickerSentiment("MSFT", 0.3, "ok", headline("x2"))
    scores = {"LLY": strong, "MSFT": mild}
    assert select_news_alerts(scores, ["LLY", "MSFT"], ns, NOW, 0.6) == [strong]
    assert select_news_alerts(scores, ["LLY", "MSFT"], ns, NOW, 0.6) == []


def test_news_is_only_a_note_on_signals():
    sig = Signal("AMD", Action.BUY, "swing", "breakout_20d", "Breakout", "r", 100.0)
    bearish = NewsView({"AMD": TickerSentiment("AMD", -0.7, "probe", None)}, note_threshold=0.4)
    mild = NewsView({"AMD": TickerSentiment("AMD", -0.1, "meh", None)}, note_threshold=0.4)
    lines = signal_lines([sig], bearish)
    assert lines[0].startswith("🟢 <b>BUY AMD</b>")
    assert any("Very bearish" in line for line in lines)
    assert not any("📰" in line for line in signal_lines([sig], mild))
