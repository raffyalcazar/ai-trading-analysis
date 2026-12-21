"""Growth-quality score for companies, from yfinance `Ticker.info` fields.

The checklist (revenue/earnings growth, ROE, cash flow, valuation vs growth) and the four labels are
adapted from the `growth_quality` strategy in ZhuLinsen/daily_stock_analysis (MIT licence), turned
into a deterministic score instead of an LLM prompt.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from trading_analysis.config import GrowthRules


@dataclass(frozen=True)
class GrowthScore:
    score: int
    label: str
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"score": self.score, "label": self.label, "notes": list(self.notes)}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GrowthScore:
        return cls(score=int(data["score"]), label=str(data["label"]), notes=list(data["notes"]))


def _num(info: dict[str, Any], key: str) -> float | None:
    value = info.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def label_for(score: int) -> str:
    if score >= 70:
        return "High-quality growth"
    if score >= 50:
        return "Growth being validated"
    if score >= 30:
        return "Growth slowing"
    return "Weak growth"


def score_growth(info: dict[str, Any], rules: GrowthRules) -> GrowthScore | None:
    """Return None when Yahoo has too little data to judge (e.g. funds or new listings)."""
    revenue = _num(info, "revenueGrowth")
    earnings = _num(info, "earningsGrowth")
    roe = _num(info, "returnOnEquity")
    fcf = _num(info, "freeCashflow")
    peg = _num(info, "pegRatio") or _num(info, "trailingPegRatio")
    forward_pe = _num(info, "forwardPE")
    target = _num(info, "targetMeanPrice")
    price = _num(info, "currentPrice") or _num(info, "regularMarketPrice")

    if revenue is None and earnings is None and roe is None:
        return None

    score = 0
    notes: list[str] = []

    if revenue is not None:
        rev_pct = revenue * 100
        if rev_pct >= rules.strong_revenue_growth_pct:
            score += 25
        elif rev_pct >= rules.min_revenue_growth_pct:
            score += 15
        elif rev_pct > 0:
            score += 5
        notes.append(f"Revenue {rev_pct:+.0f}% YoY")

    if earnings is not None:
        earn_pct = earnings * 100
        if earn_pct >= rules.min_earnings_growth_pct:
            score += 20
        elif earn_pct > 0:
            score += 10
        notes.append(f"Earnings {earn_pct:+.0f}% YoY")

    if roe is not None:
        roe_pct = roe * 100
        if roe_pct >= rules.min_roe_pct:
            score += 15
        elif roe_pct > 0:
            score += 5
        notes.append(f"ROE {roe_pct:.0f}%")

    if fcf is not None:
        if fcf > 0:
            score += 15
        notes.append("FCF positive" if fcf > 0 else "FCF negative")

    if peg is not None and peg > 0:
        if peg <= rules.max_peg:
            score += 15
        elif peg <= rules.max_peg * 2:
            score += 5
        else:
            score -= 10
        notes.append(f"PEG {peg:.1f}")
    elif forward_pe is not None and forward_pe > 0:
        if forward_pe <= 25:
            score += 10
        elif forward_pe <= 40:
            score += 5
        elif forward_pe > 60:
            score -= 10
        notes.append(f"Fwd P/E {forward_pe:.0f}")

    if target is not None and price:
        upside = (target / price - 1) * 100
        if upside >= rules.min_analyst_upside_pct:
            score += 10
        notes.append(f"Analyst target {upside:+.0f}%")

    score = max(0, min(100, score))
    return GrowthScore(score=score, label=label_for(score), notes=notes)
