"""Pydantic v2 schemas for all 6 agents, Veto Gate, Broker, and shared TradingState."""

from __future__ import annotations

import operator
from datetime import datetime, timezone
from enum import Enum
from typing import Annotated, Any, Literal
from typing_extensions import TypedDict

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


# =============================================================================
# Core Enums
# =============================================================================


class Timeframe(str, Enum):
    M15 = "M15"
    H1 = "H1"
    H4 = "H4"
    D1 = "D1"


class TradingSession(str, Enum):
    ASIAN = "Asian"
    LONDON = "London"
    NY = "NY"
    OVERLAP = "Overlap"
    ROLLOVER = "Rollover"


class VolatilityRegime(str, Enum):
    LOW = "low"
    NORMAL = "normal"
    EXTREME = "extreme"


class SpreadStatus(str, Enum):
    TIGHT = "tight"
    NORMAL = "normal"
    ELEVATED = "elevated"
    SPIKE = "spike"


class BiasDirection(str, Enum):
    BULLISH = "bullish"
    BEARISH = "bearish"
    NEUTRAL = "neutral"


class TradeAction(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"


class OrderType(str, Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    STOP = "STOP"
    NONE = "NONE"


class NodeStatus(str, Enum):
    OK = "ok"
    WARNING = "warning"
    RETRY = "retry"
    VETOED = "vetoed"
    ERROR = "error"
    SKIPPED = "skipped"


class RunStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    EXECUTED = "EXECUTED"
    NO_TRADE = "NO_TRADE"
    HOLD = "HOLD"
    ERROR = "ERROR"


# =============================================================================
# Input Market Data & Account Schemas
# =============================================================================


class TimeframeSnapshot(BaseModel):
    """OHLCV + spread + ATR-14 snapshot for a single XAU/USD timeframe."""

    model_config = ConfigDict(extra="forbid")

    timeframe: Timeframe
    open: float = Field(..., gt=0.0)
    high: float = Field(..., gt=0.0)
    low: float = Field(..., gt=0.0)
    close: float = Field(..., gt=0.0)
    volume: float = Field(..., ge=0.0)
    spread: float = Field(..., ge=0.0, description="Current spread in pips (1 pip = $0.10 on XAU/USD)")
    atr_14: float = Field(..., ge=0.0, description="14-period Average True Range in USD")
    ema_20: float | None = Field(default=None, gt=0.0)
    ema_50: float | None = Field(default=None, gt=0.0)
    ema_200: float | None = Field(default=None, gt=0.0)
    rsi_14: float | None = Field(default=None, ge=0.0, le=100.0)
    macd_line: float | None = None
    macd_signal: float | None = None
    macd_histogram: float | None = None

    @model_validator(mode="after")
    def validate_ohlc_bounds(self) -> TimeframeSnapshot:
        if self.high < max(self.open, self.close, self.low):
            raise ValueError(f"{self.timeframe.value}: high must be >= open, close, and low")
        if self.low > min(self.open, self.close, self.high):
            raise ValueError(f"{self.timeframe.value}: low must be <= open, close, and high")
        return self


class MacroEvent(BaseModel):
    """Scheduled or active high-impact economic event affecting XAU/USD."""

    model_config = ConfigDict(extra="forbid")

    event_id: str
    title: str
    currency: str = "USD"
    impact: Literal["low", "medium", "high"]
    scheduled_time_utc: str
    category: Literal["CPI", "NFP", "FOMC", "POWELL_SPEECH", "PCE", "GDP", "GEOPOLITICAL", "OTHER"] = "OTHER"


class MacroInputs(BaseModel):
    """Raw macro & news feed inputs passed to Sentiment Agent."""

    model_config = ConfigDict(extra="forbid")

    dxy_level: float = Field(..., gt=0.0)
    dxy_change_pct: float
    us10y_real_yield_pct: float
    us10y_change_bps: float
    news_headlines: list[str] = Field(default_factory=list)
    geopolitical_alerts: list[str] = Field(default_factory=list)


class AccountState(BaseModel):
    """Broker account state used for hard capital-preservation checks."""

    model_config = ConfigDict(extra="forbid")

    equity_usd: float = Field(..., gt=0.0)
    balance_usd: float = Field(..., gt=0.0)
    daily_realized_pnl_usd: float = 0.0
    daily_unrealized_pnl_usd: float = 0.0
    daily_drawdown_pct: float = Field(default=0.0, ge=0.0)
    open_xauusd_positions: int = Field(default=0, ge=0)
    open_exposure_lots: float = Field(default=0.0, ge=0.0)
    estimated_slippage_pips: float = Field(default=0.3, ge=0.0)


# =============================================================================
# Agent 1: Market Scanner Schema
# =============================================================================


class MarketContext(BaseModel):
    """Structured output from market_scanner_node."""

    model_config = ConfigDict(extra="forbid")

    session: TradingSession
    volatility_regime: VolatilityRegime
    spread_pips: float = Field(..., ge=0.0)
    spread_status: SpreadStatus
    thin_liquidity: bool = False
    abnormal_slippage_risk: bool = False
    active_macro_catalysts: list[str] = Field(default_factory=list)
    news_blackout_active: bool = False
    minutes_to_nearest_high_impact: int | None = None
    data_freshness_seconds: float = Field(..., ge=0.0)
    summary: str


# =============================================================================
# Agent 2: Liquidity Agent Schema
# =============================================================================


class LiquidityPool(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: float = Field(..., gt=0.0)
    pool_type: Literal["BSL", "SSL"]
    timeframe: Timeframe
    strength: Literal["weak", "moderate", "strong"]
    notes: str = ""


class PriceZone(BaseModel):
    model_config = ConfigDict(extra="forbid")

    zone_type: Literal["OB_BULLISH", "OB_BEARISH", "FVG_BULLISH", "FVG_BEARISH"]
    timeframe: Timeframe
    low: float = Field(..., gt=0.0)
    high: float = Field(..., gt=0.0)
    filled: bool = False

    @model_validator(mode="after")
    def validate_zone(self) -> PriceZone:
        if self.high < self.low:
            raise ValueError("PriceZone high must be >= low")
        return self


class SweepEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_level: Literal["ASIAN_HIGH", "ASIAN_LOW", "LONDON_HIGH", "LONDON_LOW", "PDH", "PDL", "EQH", "EQL"]
    price: float = Field(..., gt=0.0)
    direction: Literal["upside_sweep", "downside_sweep"]
    confirmed_rejection: bool


class LiquidityReport(BaseModel):
    """Structured output from liquidity_node."""

    model_config = ConfigDict(extra="forbid")

    bsl_pools: list[LiquidityPool] = Field(default_factory=list)
    ssl_pools: list[LiquidityPool] = Field(default_factory=list)
    equal_highs: list[float] = Field(default_factory=list)
    equal_lows: list[float] = Field(default_factory=list)
    order_blocks: list[PriceZone] = Field(default_factory=list)
    fair_value_gaps: list[PriceZone] = Field(default_factory=list)
    sweeps_detected: list[SweepEvent] = Field(default_factory=list)
    stop_hunt_probability: float = Field(..., ge=0.0, le=1.0)
    active_unconfirmed_stop_hunt: bool = False
    stop_hunt_against_direction: BiasDirection = BiasDirection.NEUTRAL
    liquidity_bias: BiasDirection = BiasDirection.NEUTRAL
    summary: str


# =============================================================================
# Agent 3: Technical Agent Schema
# =============================================================================


class TimeframeTechnicals(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timeframe: Timeframe
    trend_bias: BiasDirection
    structure_event: Literal["BOS_BULL", "BOS_BEAR", "CHOCH_BULL", "CHOCH_BEAR", "RANGE"]
    rsi_14: float = Field(..., ge=0.0, le=100.0)
    macd_state: Literal["bullish_cross", "bearish_cross", "bullish_momentum", "bearish_momentum", "neutral"]
    ema_alignment: Literal["bullish_stack", "bearish_stack", "mixed"]
    momentum_divergence: Literal["none", "bullish_regular", "bearish_regular", "bullish_hidden", "bearish_hidden"] = "none"


class ProposedTradeSetup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: TradeAction
    entry_price: float | None = Field(default=None, gt=0.0)
    stop_loss: float | None = Field(default=None, gt=0.0)
    take_profit: float | None = Field(default=None, gt=0.0)
    expected_rr: float | None = Field(default=None, ge=0.0)
    invalidation_notes: str = ""


class TechnicalReport(BaseModel):
    """Structured output from technical_node."""

    model_config = ConfigDict(extra="forbid")

    timeframe_analysis: dict[str, TimeframeTechnicals]
    overall_bias: BiasDirection
    confidence: float = Field(..., ge=0.0, le=1.0)
    bos_choch_summary: str
    rsi_14: float = Field(..., ge=0.0, le=100.0)
    macd_summary: str
    ema_20_50_200_alignment: str
    key_support_levels: list[float] = Field(default_factory=list)
    key_resistance_levels: list[float] = Field(default_factory=list)
    proposed_setup: ProposedTradeSetup
    confluence_score: float = Field(..., ge=0.0, le=1.0)
    selected_strategy: str | None = None
    strategy_signals: list[dict[str, Any]] = Field(default_factory=list)
    summary: str


# =============================================================================
# Agent 4: Sentiment Agent Schema
# =============================================================================


class SentimentReport(BaseModel):
    """Structured output from sentiment_node."""

    model_config = ConfigDict(extra="forbid")

    dxy_correlation_bias: BiasDirection
    us10y_real_yield_trend: Literal["rising", "falling", "flat"]
    macro_news_sentiment_score: float = Field(
        ...,
        ge=-1.0,
        le=1.0,
        description="Weighted Fed/CPI/NFP/macro polarity score for XAU/USD (-1.0 bearish to +1.0 bullish)",
    )
    geopolitical_safe_haven_flag: bool = False
    directional_bias: BiasDirection
    confidence: float = Field(..., ge=0.0, le=1.0)
    key_drivers: list[str] = Field(default_factory=list)
    summary: str


# =============================================================================
# Veto Gate Schema
# =============================================================================


class VetoGateResult(BaseModel):
    """Deterministic pre-risk or post-risk veto gate output."""

    model_config = ConfigDict(extra="forbid")

    passed: bool
    stage: Literal["pre_risk", "post_risk"] = "pre_risk"
    triggered_by: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    risk_score: float = Field(..., ge=0.0, le=1.0, description="0.0 (safe) to 1.0 (critical abort)")


# =============================================================================
# Agent 5: Risk Management Schema
# =============================================================================


class RiskPlan(BaseModel):
    """Structured output from risk_node."""

    model_config = ConfigDict(extra="forbid")

    approved: bool
    action: TradeAction
    entry_price: float | None = Field(default=None, gt=0.0)
    stop_loss: float | None = Field(default=None, gt=0.0)
    take_profit: float | None = Field(default=None, gt=0.0)
    atr_buffer_usd: float = Field(default=0.0, ge=0.0)
    lot_size: float = Field(default=0.0, ge=0.0)
    risk_amount_usd: float = Field(default=0.0, ge=0.0)
    risk_pct: float = Field(default=0.0, ge=0.0)
    rr_ratio: float = Field(default=0.0, ge=0.0)
    sl_tp_valid: bool = False
    daily_drawdown_used_pct: float = Field(default=0.0, ge=0.0)
    daily_drawdown_remaining_pct: float = Field(default=0.0, ge=0.0)
    max_exposure_check_passed: bool = False
    rejection_reasons: list[str] = Field(default_factory=list)
    summary: str


# =============================================================================
# Agent 6: Execution Agent Schema
# =============================================================================


class ExecutionOrder(BaseModel):
    """Structured output from execution_node."""

    model_config = ConfigDict(extra="forbid")

    action: TradeAction
    order_type: OrderType
    symbol: Literal["XAU/USD"] = "XAU/USD"
    entry: float | None = Field(default=None, gt=0.0)
    stop_loss: float | None = Field(default=None, gt=0.0)
    take_profit: float | None = Field(default=None, gt=0.0)
    lot_size: float = Field(default=0.0, ge=0.0)
    idempotency_key: str
    mode: Literal["dry-run", "live"] = "dry-run"
    broker_provider: str = "paper"
    slippage_pips: float = Field(default=0.0, ge=0.0)
    slippage_within_bounds: bool = True
    broker_order_id: str | None = None
    broker_status: Literal["FILLED", "ACCEPTED", "REJECTED", "NO_TRADE", "DUPLICATE_IGNORED"] = "NO_TRADE"
    broker_response: dict[str, Any] = Field(default_factory=dict)
    executed_at_utc: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    summary: str


# =============================================================================
# Observability Audit Log
# =============================================================================


class AuditEntry(BaseModel):
    """Append-only structured audit entry streamed to the trading dashboard."""

    model_config = ConfigDict(extra="forbid")

    node: str
    status: NodeStatus
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)


# =============================================================================
# Shared LangGraph State (TypedDict + Pydantic Validator)
# =============================================================================


class TradingState(TypedDict, total=False):
    """Shared typed state passed across all nodes in the LangGraph StateGraph.

    Note:
        `audit_log` uses `operator.add` reducer so parallel fan-out branches
        (liquidity_node, technical_node, sentiment_node) safely append entries.
    """

    run_id: str
    symbol: Literal["XAU/USD"]
    timestamp_utc: str
    reference_now_utc: str  # Optional override for deterministic backtesting/harness runs
    timeframe_data: dict[str, dict[str, Any]]
    macro_events: list[dict[str, Any]]
    macro_inputs: dict[str, Any]
    account_state: dict[str, Any]
    liquidity_signals: dict[str, Any]
    technical_override: dict[str, Any]
    candle_history: dict[str, list[dict[str, Any]]]
    strategy_registry: dict[str, Any]
    strategy_suite: dict[str, Any]

    market_context: dict[str, Any]
    liquidity_report: dict[str, Any]
    technical_report: dict[str, Any]
    sentiment_report: dict[str, Any]
    veto_gate_result: dict[str, Any]
    risk_plan: dict[str, Any]
    execution_order: dict[str, Any]

    final_status: str
    audit_log: Annotated[list[dict[str, Any]], operator.add]


class TradingStateModel(BaseModel):
    """Pydantic v2 mirror of TradingState for strict boundary validation & dashboard snapshots."""

    model_config = ConfigDict(extra="ignore")

    run_id: str = ""
    symbol: Literal["XAU/USD"] = "XAU/USD"
    timestamp_utc: str
    timeframe_data: dict[str, TimeframeSnapshot]
    strategy_suite: dict[str, Any] | None = None
    market_context: MarketContext | None = None
    liquidity_report: LiquidityReport | None = None
    technical_report: TechnicalReport | None = None
    sentiment_report: SentimentReport | None = None
    veto_gate_result: VetoGateResult | None = None
    risk_plan: RiskPlan | None = None
    execution_order: ExecutionOrder | None = None
    final_status: RunStatus = RunStatus.PENDING
    audit_log: list[AuditEntry] = Field(default_factory=list)

    @field_validator("timestamp_utc")
    @classmethod
    def validate_iso_timestamp(cls, value: str) -> str:
        parse_iso_utc(value)
        return value


def parse_iso_utc(ts: str) -> datetime:
    """Parse an ISO-8601 timestamp string into a timezone-aware UTC datetime."""
    normalized = ts.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()
