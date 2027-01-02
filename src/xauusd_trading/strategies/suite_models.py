"""Standardized Pydantic v2 models for the 32-Strategy Institutional XAU/USD Engine."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

StrategyCategory = Literal["SMC", "INSTITUTIONAL", "LEVELS", "PATTERNS", "INDICATORS", "ALT"]
StrategyTier = Literal["A", "B", "C", "D", "EXP"]
RegimeFit = Literal["trending", "ranging", "breakout", "session", "macro"]
SignalDirection = Literal["LONG", "SHORT", "NEUTRAL"]
MarketRegime = Literal["trending", "ranging", "breakout", "session"]

DEFAULT_TIER_WEIGHTS: dict[StrategyTier, float] = {
    "A": 1.5,
    "B": 1.2,
    "C": 0.5,
    "D": 0.2,
    "EXP": 0.0,
}


class StrategySignal(BaseModel):
    """Standardized output returned by every detector in the 32-strategy suite."""

    model_config = ConfigDict(extra="forbid")

    name: str
    category: StrategyCategory
    tier: StrategyTier
    regime_fit: RegimeFit
    direction: SignalDirection
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    key_levels: dict[str, float] = Field(default_factory=dict)
    reason: str
    enabled: bool = True
    weight: float = Field(default=1.0, ge=0.0)


class ChartOverlays(BaseModel):
    """Price zones & indicators exposed to AgentChartStage toggleable overlays."""

    model_config = ConfigDict(extra="forbid")

    asian_high: float | None = None
    asian_low: float | None = None
    pdh: float | None = None
    pdl: float | None = None
    poc: float | None = None
    weekly_open: float | None = None
    fib_382: float | None = None
    fib_500: float | None = None
    fib_618: float | None = None
    fib_650: float | None = None
    fvg_low: float | None = None
    fvg_high: float | None = None
    fvg_direction: Literal["LONG", "SHORT"] | None = None
    ob_low: float | None = None
    ob_high: float | None = None
    ob_direction: Literal["LONG", "SHORT"] | None = None
    vwap: float | None = None
    bb_upper: float | None = None
    bb_lower: float | None = None
    bb_squeeze: bool = False


class StrategySuiteSnapshot(BaseModel):
    """Full 32-strategy evaluation snapshot streamed over WS & logged in audit_log."""

    model_config = ConfigDict(extra="forbid")

    timestamp_utc: str
    timeframe: str = "M15"
    active_regime: MarketRegime
    dominant_direction: SignalDirection
    confluence_score: float = Field(default=0.0, ge=-1.0, le=1.0)
    weighted_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    agreeing_ab_count: int = 0
    anti_overload_blocked: bool = False
    adr_exhaustion_warning: bool = False
    sr_trap_penalized: bool = False
    entry_trigger_confirmed: bool = False
    entry_trigger_sources: list[str] = Field(default_factory=list)
    structural_sl_anchor: float | None = None
    signals: list[StrategySignal] = Field(default_factory=list)
    overlays: ChartOverlays = Field(default_factory=ChartOverlays)
    agent_buckets: dict[str, list[str]] = Field(default_factory=dict)
    summary: str = ""

    def to_compact_ws_payload(self) -> dict[str, Any]:
        """Serialize compactly for FastAPI /ws/trading telemetry."""
        return self.model_dump(mode="json")

    def to_audit_summary(self) -> dict[str, Any]:
        """Compact summary safe for public.audit_logs JSONB payload."""
        longs = sum(1 for s in self.signals if s.direction == "LONG" and s.enabled)
        shorts = sum(1 for s in self.signals if s.direction == "SHORT" and s.enabled)
        tier_ab = [
            f"{s.name}:{s.direction}"
            for s in self.signals
            if s.tier in ("A", "B") and s.direction != "NEUTRAL" and s.enabled
        ]
        return {
            "active_regime": self.active_regime,
            "dominant_direction": self.dominant_direction,
            "confluence_score": self.confluence_score,
            "weighted_confidence": self.weighted_confidence,
            "long_count": longs,
            "short_count": shorts,
            "neutral_count": len(self.signals) - longs - shorts,
            "agreeing_ab_count": self.agreeing_ab_count,
            "anti_overload_blocked": self.anti_overload_blocked,
            "adr_exhaustion_warning": self.adr_exhaustion_warning,
            "sr_trap_penalized": self.sr_trap_penalized,
            "entry_trigger_confirmed": self.entry_trigger_confirmed,
            "active_tier_ab": tier_ab[:12],
        }
