"""Multi-strategy pattern recognition, causal backtesting, and auto-selection engine."""

from __future__ import annotations

from xauusd_trading.strategies.backtester import (
    backtest_strategy,
    evaluate_multi_strategy,
    load_registry,
    run_backtest_suite,
    save_registry,
)
from xauusd_trading.strategies.detectors import ALL_STRATEGIES
from xauusd_trading.strategies.models import (
    BacktestGateConfig,
    BacktestTrade,
    MultiStrategySelection,
    OHLCVBar,
    StrategyBacktestResult,
    StrategyRegistry,
    StrategySignal,
)

__all__ = [
    "ALL_STRATEGIES",
    "BacktestGateConfig",
    "BacktestTrade",
    "MultiStrategySelection",
    "OHLCVBar",
    "StrategyBacktestResult",
    "StrategyRegistry",
    "StrategySignal",
    "backtest_strategy",
    "evaluate_multi_strategy",
    "load_registry",
    "run_backtest_suite",
    "save_registry",
]
