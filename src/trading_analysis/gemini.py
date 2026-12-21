"""Minimal Gemini REST client (generateContent) shared by the AI summary and news sentiment."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import requests

logger = logging.getLogger(__name__)

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


@dataclass(frozen=True)
class GeminiResult:
    text: str | None
    quota_exhausted: bool = False


def _extract_text(body: dict[str, Any]) -> str:
    parts = (body.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
    return "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()


def generate(
    api_key: str,
    model: str,
    prompt: str,
    *,
    json_output: bool = False,
    temperature: float = 0.3,
    timeout: float = 90,
) -> GeminiResult:
    """One generateContent call. HTTP 429 (RESOURCE_EXHAUSTED) is reported as quota_exhausted."""
    config: dict[str, Any] = {"temperature": temperature}
    if json_output:
        config["responseMimeType"] = "application/json"
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": config}
    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
    try:
        resp = requests.post(
            ENDPOINT.format(model=model), headers=headers, json=body, timeout=timeout
        )
    except requests.RequestException as exc:
        logger.warning("Gemini request failed (%s): %s", model, exc)
        return GeminiResult(None)
    if resp.status_code == 429:
        logger.warning("Gemini quota/rate limit hit (%s): %s", model, resp.text[:300])
        return GeminiResult(None, quota_exhausted=True)
    if resp.status_code != 200:
        logger.warning("Gemini (%s) HTTP %s: %s", model, resp.status_code, resp.text[:300])
        return GeminiResult(None)
    text = _extract_text(resp.json())
    if not text:
        logger.warning("Gemini (%s) returned no text", model)
    return GeminiResult(text or None)
