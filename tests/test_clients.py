from unittest.mock import MagicMock

import pytest

from trading_analysis import ai_summary, gemini, telegram


def response(status: int, body: dict | None = None, text: str = "") -> MagicMock:
    resp = MagicMock(status_code=status, text=text)
    resp.json.return_value = body or {}
    return resp


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(telegram.time, "sleep", lambda _: None)


def test_telegram_retries_rate_limit_then_falls_back_to_plain_text(monkeypatch):
    calls = []
    replies = iter(
        [
            response(429, {"parameters": {"retry_after": 1}}),
            response(400, text="Bad Request: can't parse entities"),
            response(200, {"ok": True}),
        ]
    )

    def fake_post(url, json, timeout):
        calls.append(dict(json))
        return next(replies)

    monkeypatch.setattr(telegram.requests, "post", fake_post)
    client = telegram.TelegramClient("TOKEN", "123")
    assert client.send("<b>Hi &amp; bye</b>", silent=True)
    assert calls[-1]["text"] == "Hi & bye"
    assert "parse_mode" not in calls[-1]
    assert calls[-1]["disable_notification"] is True


def test_send_all_only_first_chunk_makes_sound(monkeypatch):
    sent = []
    monkeypatch.setattr(
        telegram.requests,
        "post",
        lambda url, json, timeout: (
            sent.append(json["disable_notification"]) or response(200, {"ok": True})
        ),
    )
    assert telegram.TelegramClient("T", "1").send_all(["a", "b", "c"])
    assert sent == [False, True, True]


def test_gemini_falls_back_to_lite_model_and_skips_thoughts(monkeypatch):
    urls = []
    replies = iter(
        [
            response(429, text="quota"),
            response(
                200,
                {
                    "candidates": [
                        {"content": {"parts": [{"text": "hmm", "thought": True}, {"text": "Ok."}]}}
                    ]
                },
            ),
        ]
    )

    def fake_post(url, headers, json, timeout):
        urls.append(url)
        assert headers["x-goog-api-key"] == "KEY"
        return next(replies)

    monkeypatch.setattr(gemini.requests, "post", fake_post)
    assert ai_summary.generate_summary("KEY", "gemini-flash-latest", {"a": 1}) == "Ok."
    assert "gemini-flash-lite-latest" in urls[-1]
