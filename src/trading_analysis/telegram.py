"""Telegram Bot API sender.

Retry with exponential backoff, 429 `retry_after` handling and the plain-text fallback on
HTML parse errors are adapted from `src/notification_sender/telegram_sender.py` in
ZhuLinsen/daily_stock_analysis (MIT licence).
"""

from __future__ import annotations

import html
import logging
import re
import time

import requests

logger = logging.getLogger(__name__)

API_URL = "https://api.telegram.org/bot{token}/sendMessage"
MAX_MESSAGE_LENGTH = 4096
PARSE_ERROR_MARKERS = ("can't parse entities", "unsupported start tag", "unexpected end tag")


def strip_html(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", text))


def _retry_after(response: requests.Response, attempt: int) -> int:
    try:
        value = response.json().get("parameters", {}).get("retry_after")
        return max(int(value), 0)
    except (AttributeError, ValueError, TypeError):
        return 2**attempt


class TelegramClient:
    def __init__(self, token: str, chat_id: str, timeout: float = 15, max_retries: int = 3):
        self._url = API_URL.format(token=token)
        self._token = token
        self._chat_id = chat_id
        self._timeout = timeout
        self._max_retries = max_retries

    def send(self, text: str, *, silent: bool = False, as_html: bool = True) -> bool:
        payload = {
            "chat_id": self._chat_id,
            "text": text,
            "disable_web_page_preview": True,
            "disable_notification": silent,
        }
        if as_html:
            payload["parse_mode"] = "HTML"
        for attempt in range(1, self._max_retries + 1):
            try:
                resp = requests.post(self._url, json=payload, timeout=self._timeout)
            except (requests.ConnectionError, requests.Timeout) as exc:
                if attempt == self._max_retries:
                    logger.error(
                        "Telegram request failed: %s", str(exc).replace(self._token, "***")
                    )
                    return False
                time.sleep(2**attempt)
                continue

            if resp.status_code == 200 and resp.json().get("ok"):
                return True
            if resp.status_code == 429 and attempt < self._max_retries:
                time.sleep(_retry_after(resp, attempt))
                continue
            if resp.status_code >= 500 and attempt < self._max_retries:
                time.sleep(2**attempt)
                continue
            if as_html and any(m in resp.text.lower() for m in PARSE_ERROR_MARKERS):
                logger.warning("Telegram rejected HTML; retrying as plain text")
                return self.send(strip_html(text), silent=silent, as_html=False)
            # Never log the URL: it contains the bot token.
            logger.error("Telegram error HTTP %s: %s", resp.status_code, resp.text[:300])
            return False
        return False

    def send_all(self, chunks: list[str], *, silent: bool = False) -> bool:
        """Send chunks in order; only the first one may make a sound."""
        ok = True
        for i, chunk in enumerate(chunks):
            ok = self.send(chunk, silent=silent or i > 0) and ok
            if i < len(chunks) - 1:
                time.sleep(0.5)
        return ok
