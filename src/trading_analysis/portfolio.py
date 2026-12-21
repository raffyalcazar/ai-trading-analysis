"""Holdings, P&L snapshot, and look-through exposure across funds."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import yaml

VALID_STYLES = ("long_term", "swing")


@dataclass(frozen=True)
class Holding:
    ticker: str
    shares: float
    avg_cost: float
    is_fund: bool = False
    fund_type: str | None = None
    # Percent of the fund held in a given company, e.g. {"MSFT": 6} for SPY.
    equity_holding_weights: dict[str, float] = field(default_factory=dict)
    styles: tuple[str, ...] = ("long_term",)


def _parse_holding(raw: dict[str, Any]) -> Holding:
    if not isinstance(raw, dict):
        raise ValueError(f"Each holding must be a mapping, got: {raw!r}")
    try:
        ticker = str(raw["ticker"]).strip().upper()
        shares = float(raw["shares"])
        avg_cost = float(raw["avg_cost"])
    except KeyError as exc:
        raise ValueError(f"Holding is missing required key {exc}: {raw!r}") from exc
    if shares <= 0 or avg_cost <= 0:
        raise ValueError(f"{ticker}: shares and avg_cost must be positive")

    styles_raw = raw.get("styles", raw.get("style", "long_term"))
    styles = tuple([styles_raw] if isinstance(styles_raw, str) else styles_raw)
    bad = [s for s in styles if s not in VALID_STYLES]
    if bad:
        raise ValueError(f"{ticker}: unknown style(s) {bad}; use {VALID_STYLES}")

    weights = {
        str(k).upper(): float(v) for k, v in (raw.get("equity_holding_weights") or {}).items()
    }
    if sum(weights.values()) > 100:
        raise ValueError(f"{ticker}: equity_holding_weights add up to more than 100%")

    return Holding(
        ticker=ticker,
        shares=shares,
        avg_cost=avg_cost,
        is_fund=bool(raw.get("is_fund", False)),
        fund_type=raw.get("fund_type"),
        equity_holding_weights=weights,
        styles=styles,
    )


def parse_portfolio(text: str) -> list[Holding]:
    data = yaml.safe_load(text) or {}
    raw_holdings = data.get("holdings") if isinstance(data, dict) else None
    if not raw_holdings:
        raise ValueError("Portfolio YAML must contain a non-empty 'holdings' list")
    holdings = [_parse_holding(h) for h in raw_holdings]
    tickers = [h.ticker for h in holdings]
    dupes = {t for t in tickers if tickers.count(t) > 1}
    if dupes:
        raise ValueError(f"Duplicate holdings: {', '.join(sorted(dupes))}")
    return holdings


@dataclass(frozen=True)
class Position:
    holding: Holding
    price: float
    prev_close: float
    value: float
    cost: float
    pnl: float
    pnl_pct: float
    day_change: float
    day_change_pct: float
    weight_pct: float


@dataclass(frozen=True)
class PortfolioSnapshot:
    positions: list[Position]
    total_value: float
    total_cost: float
    total_pnl: float
    total_pnl_pct: float
    day_change: float
    day_change_pct: float
    missing: list[str]


def build_snapshot(
    holdings: list[Holding], quotes: dict[str, tuple[float, float]]
) -> PortfolioSnapshot:
    """quotes maps ticker -> (last price, previous close)."""
    rows = []
    missing = []
    for h in holdings:
        if h.ticker not in quotes:
            missing.append(h.ticker)
            continue
        price, prev = quotes[h.ticker]
        rows.append((h, price, prev, h.shares * price, h.shares * h.avg_cost))

    total_value = sum(r[3] for r in rows)
    total_cost = sum(r[4] for r in rows)
    prev_value = sum(h.shares * prev for h, _, prev, _, _ in rows)

    positions = [
        Position(
            holding=h,
            price=price,
            prev_close=prev,
            value=value,
            cost=cost,
            pnl=value - cost,
            pnl_pct=(value / cost - 1) * 100 if cost else 0.0,
            day_change=h.shares * (price - prev),
            day_change_pct=(price / prev - 1) * 100 if prev else 0.0,
            weight_pct=value / total_value * 100 if total_value else 0.0,
        )
        for h, price, prev, value, cost in rows
    ]
    positions.sort(key=lambda p: p.value, reverse=True)
    return PortfolioSnapshot(
        positions=positions,
        total_value=total_value,
        total_cost=total_cost,
        total_pnl=total_value - total_cost,
        total_pnl_pct=(total_value / total_cost - 1) * 100 if total_cost else 0.0,
        day_change=total_value - prev_value,
        day_change_pct=(total_value / prev_value - 1) * 100 if prev_value else 0.0,
        missing=missing,
    )


def look_through_exposure(snapshot: PortfolioSnapshot) -> dict[str, float]:
    """Percent of portfolio exposed to each company, counting known fund constituents.

    The part of a fund not covered by equity_holding_weights is reported as "<FUND> (rest)".
    """
    if not snapshot.total_value:
        return {}
    exposure: dict[str, float] = {}
    for p in snapshot.positions:
        h = p.holding
        if h.is_fund:
            covered = 0.0
            for name, weight in h.equity_holding_weights.items():
                exposure[name] = exposure.get(name, 0.0) + p.value * weight / 100
                covered += weight
            rest = p.value * (100 - covered) / 100
            if rest > 0:
                key = f"{h.ticker} (rest)"
                exposure[key] = exposure.get(key, 0.0) + rest
        else:
            exposure[h.ticker] = exposure.get(h.ticker, 0.0) + p.value
    pct = {k: v / snapshot.total_value * 100 for k, v in exposure.items()}
    return dict(sorted(pct.items(), key=lambda kv: kv[1], reverse=True))
