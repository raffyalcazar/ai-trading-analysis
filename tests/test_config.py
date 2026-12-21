from pathlib import Path

import pytest

from trading_analysis.config import load_strategy, strategy_from_dict

ROOT = Path(__file__).resolve().parents[1]


def test_repo_strategy_file_loads():
    cfg = load_strategy(ROOT / "config" / "strategy.yaml")
    assert cfg.long_term.fund_dip_levels_pct == (5.0, 10.0, 15.0, 20.0, 30.0)
    assert "VOO" in cfg.watchlist.funds


def test_unknown_keys_are_rejected():
    with pytest.raises(ValueError, match="take_proft"):
        strategy_from_dict({"swing": {"take_proft": 10}})
