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
from xauusd_trading.strategies.registry import (
    AGENT_STRATEGY_MAP,
    STRATEGY_DETECTORS,
    InstitutionalStrategyRegistry,
    detect_market_regime,
    extract_agent_strategy_summary,
)
from xauusd_trading.strategies.suite_models import (
    DEFAULT_TIER_WEIGHTS,
    ChartOverlays,
    StrategySignal as InstitutionalStrategySignal,
    StrategySuiteSnapshot,
)

__all__ = [
    "AGENT_STRATEGY_MAP",
    "ALL_STRATEGIES",
    "DEFAULT_TIER_WEIGHTS",
    "STRATEGY_DETECTORS",
    "BacktestGateConfig",
    "BacktestTrade",
    "ChartOverlays",
    "InstitutionalStrategyRegistry",
    "InstitutionalStrategySignal",
    "MultiStrategySelection",
    "OHLCVBar",
    "StrategyBacktestResult",
    "StrategyRegistry",
    "StrategySignal",
    "StrategySuiteSnapshot",
    "backtest_strategy",
    "detect_market_regime",
    "evaluate_multi_strategy",
    "extract_agent_strategy_summary",
    "load_registry",
    "run_backtest_suite",
    "save_registry",
]
