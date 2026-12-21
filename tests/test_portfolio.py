import pytest

from trading_analysis.portfolio import build_snapshot, look_through_exposure, parse_portfolio

PORTFOLIO = """
holdings:
  - {ticker: msft, shares: 1, avg_cost: 400}
  - ticker: SPY
    shares: 2
    avg_cost: 500
    is_fund: true
    fund_type: broad_equity
    equity_holding_weights: {MSFT: 6}
"""


def test_parse_and_snapshot_pnl():
    holdings = parse_portfolio(PORTFOLIO)
    assert holdings[0].ticker == "MSFT"
    assert holdings[1].equity_holding_weights == {"MSFT": 6.0}

    snap = build_snapshot(holdings, {"MSFT": (440.0, 400.0), "SPY": (550.0, 545.0)})
    assert snap.total_value == pytest.approx(1540.0)
    assert snap.total_cost == pytest.approx(1400.0)
    assert snap.total_pnl_pct == pytest.approx(10.0)
    assert snap.day_change == pytest.approx(40.0 + 10.0)
    assert [p.holding.ticker for p in snap.positions] == ["SPY", "MSFT"]


def test_look_through_exposure_adds_fund_weights():
    holdings = parse_portfolio(PORTFOLIO)
    snap = build_snapshot(holdings, {"MSFT": (400.0, 400.0), "SPY": (500.0, 500.0)})
    exposure = look_through_exposure(snap)
    # MSFT: 400 direct + 6% of 1000 in SPY = 460 of 1400
    assert exposure["MSFT"] == pytest.approx(460 / 1400 * 100)
    assert exposure["SPY (rest)"] == pytest.approx(940 / 1400 * 100)


def test_missing_quotes_are_reported():
    snap = build_snapshot(parse_portfolio(PORTFOLIO), {"SPY": (500.0, 500.0)})
    assert snap.missing == ["MSFT"]


@pytest.mark.parametrize(
    "text, message",
    [
        ("holdings: []", "non-empty"),
        ("holdings: [{ticker: A, shares: 1}]", "missing required key"),
        ("holdings: [{ticker: A, shares: 1, avg_cost: 1, style: daytrade}]", "unknown style"),
        (
            "holdings: [{ticker: A, shares: 1, avg_cost: 1}, {ticker: a, shares: 2, avg_cost: 1}]",
            "Duplicate",
        ),
    ],
)
def test_invalid_portfolios_are_rejected(text, message):
    with pytest.raises(ValueError, match=message):
        parse_portfolio(text)
