import pytest

from trading_analysis.config import StrategyConfig


@pytest.fixture
def cfg() -> StrategyConfig:
    return StrategyConfig()
