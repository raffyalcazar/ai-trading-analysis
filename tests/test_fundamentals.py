from trading_analysis.config import GrowthRules
from trading_analysis.fundamentals import score_growth

RULES = GrowthRules()


def test_strong_company_scores_high():
    info = {
        "revenueGrowth": 0.25,
        "earningsGrowth": 0.30,
        "returnOnEquity": 0.35,
        "freeCashflow": 1e9,
        "pegRatio": 1.2,
        "targetMeanPrice": 120,
        "currentPrice": 100,
    }
    score = score_growth(info, RULES)
    assert score.score == 100
    assert score.label == "High-quality growth"


def test_shrinking_expensive_company_scores_low():
    info = {
        "revenueGrowth": -0.05,
        "earningsGrowth": -0.40,
        "returnOnEquity": 0.05,
        "freeCashflow": -1e8,
        "forwardPE": 90,
    }
    score = score_growth(info, RULES)
    assert score.score == 0
    assert score.label == "Weak growth"


def test_funds_and_missing_data_return_none():
    assert score_growth({"quoteType": "ETF", "trailingPE": 25}, RULES) is None
