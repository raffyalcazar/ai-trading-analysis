"""Optional AI summary for the end-of-day report via the Gemini REST API (free tier works).

Only percentages, prices, signals and public headlines are sent - never share counts or dollar
position values.
"""

from __future__ import annotations

import json
from typing import Any

from trading_analysis.gemini import generate

FALLBACK_MODEL = "gemini-flash-lite-latest"

PROMPT = """You are a careful portfolio analyst writing a short end-of-day note for a retail
investor who holds US stocks and ETFs for the long term and swing-trades some volatile companies.
Using ONLY the JSON data below, write at most 180 words of plain text (no markdown, no tables):
1. One sentence on today's market and the portfolio.
2. The most important action items from the signals (buy/sell/trim/watch) and why.
3. The main risk to watch (concentration, trend breaks, notable negative news).
4. Up to 3 interesting new candidates from the scan, if any.
Use the news sentiment only as context. Do not invent numbers or news.
Say "not financial advice" at the end.

DATA:
{data}
"""


def generate_summary(api_key: str, model: str, payload: dict[str, Any]) -> str | None:
    prompt = PROMPT.format(data=json.dumps(payload, indent=1, default=str))
    for name in dict.fromkeys([model, FALLBACK_MODEL]):
        result = generate(api_key, name, prompt)
        if result.text:
            return result.text
    return None
