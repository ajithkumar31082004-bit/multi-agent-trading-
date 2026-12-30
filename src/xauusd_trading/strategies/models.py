"""Pydantic v2 models for the modular multi-strategy pattern & backtesting engine."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from xauusd_trading.schemas import TradeAction


class OHLCVBar(BaseModel):
    """Single historical or live OHLCV candle bar."""

    model_config = ConfigDict(extra="ignore")

    timestamp: str
    open: float = Field(..., gt=0.0)
    high: float = Field(..., gt=0.0)
    low: float = Field(..., gt=0.0)
    close: float = Field(..., gt=0.0)
    volume: float = Field(default=0.0, ge=0.0)

    @model_validator(mode="after")
    def validate_bounds(self) -> OHLCVBar:
        if self.high < max(self.open, self.close, self.low):
            self.high = max(self.open, self.close, self.low)
        if self.low > min(self.open, self.close, self.high):
            self.low = min(self.open, self.close, self.high)
        return self


class StrategySignal(BaseModel):
    """Output emitted by a single chart-pattern / SMC strategy detector."""

    model_config = ConfigDict(extra="forbid")

    strategy_id: str
    strategy_name: str
    source_charts: list[str] = Field(default_factory=list)
    action: TradeAction
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    entry_price: float | None = Field(default=None, gt=0.0)
    stop_loss: float | None = Field(default=None, gt=0.0)
    take_profit: float | None = Field(default=None, gt=0.0)
    rr_ratio: float = Field(default=0.0, ge=0.0)
    pattern_level: float | None = None
    pattern_notes: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class BacktestGateConfig(BaseModel):
    """Deterministic pass/fail test-case thresholds a strategy must clear to auto-trade."""

    model_config = ConfigDict(extra="forbid")

    min_trades: int = Field(default=8, ge=1)
    min_win_rate: float = Field(default=0.34, ge=0.0, le=1.0)
    min_profit_factor: float = Field(default=1.15, ge=0.0)
    min_expectancy_r: float = Field(default=0.05)
    max_drawdown_r: float = Field(default=12.0, gt=0.0)
    require_oos_positive: bool = False


class BacktestTrade(BaseModel):
    """Single simulated trade produced by the causal bar-by-bar backtester."""

    model_config = ConfigDict(extra="forbid")

    strategy_id: str
    direction: Literal["BUY", "SELL"]
    entry_idx: int
    exit_idx: int
    entry_time: str
    exit_time: str
    entry_price: float
    stop_loss: float
    take_profit: float
    exit_price: float
    outcome: Literal["WIN", "LOSS", "TIMEOUT"]
    r_multiple: float


class StrategyBacktestResult(BaseModel):
    """Full performance scorecard and pass/fail verdict for one strategy."""

    model_config = ConfigDict(extra="forbid")

    strategy_id: str
    strategy_name: str
    dataset: str
    bars_evaluated: int
    trades: int
    wins: int
    losses: int
    timeouts: int = 0
    win_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    profit_factor: float = Field(default=0.0, ge=0.0)
    expectancy_r: float = 0.0
    total_return_r: float = 0.0
    max_drawdown_r: float = 0.0
    avg_win_r: float = 0.0
    avg_loss_r: float = 0.0
    oos_trades: int = 0
    oos_expectancy_r: float | None = None
    oos_profit_factor: float | None = None
    passed: bool = False
    fail_reasons: list[str] = Field(default_factory=list)


class StrategyRegistry(BaseModel):
    """Persisted backtest scorecard restricting auto-execution to passed strategies only."""

    model_config = ConfigDict(extra="forbid")

    generated_at_utc: str
    dataset: str
    symbol: str = "GC=F/XAU-USD"
    gate: BacktestGateConfig
    results: list[StrategyBacktestResult] = Field(default_factory=list)
    passed_strategy_ids: list[str] = Field(default_factory=list)

    def passed_map(self) -> dict[str, StrategyBacktestResult]:
        return {r.strategy_id: r for r in self.results if r.passed}


class MultiStrategySelection(BaseModel):
    """Result of evaluating all strategies and picking the best backtest-passed signal."""

    model_config = ConfigDict(extra="forbid")

    selected_signal: StrategySignal | None = None
    selected_score: float = 0.0
    all_signals: list[StrategySignal] = Field(default_factory=list)
    eligible_strategy_ids: list[str] = Field(default_factory=list)
    rejected_unpassed_ids: list[str] = Field(default_factory=list)
    conflict_detected: bool = False
    summary: str = ""
