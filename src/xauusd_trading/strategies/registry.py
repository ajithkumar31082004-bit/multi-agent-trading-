"""Regime-aware 32-Strategy Institutional Registry with Anti-Overload Guardrails."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from typing import Any

from xauusd_trading.strategies.alt_charts_experimental import (
    detect_heikin_ashi,
    detect_moon_phases,
    detect_renko,
)
from xauusd_trading.strategies.indicators import atr_series, sma_series
from xauusd_trading.strategies.indicators_volume import (
    detect_cvd_orderflow_proxy,
    detect_divergences,
    detect_ma_mean_reversion,
    detect_momentum_trend,
    detect_oscillators,
    detect_volatility_squeeze,
    detect_volume_indicators,
)
from xauusd_trading.strategies.institutional_sessions import (
    detect_asian_range_sweep,
    detect_institutional_levels,
    detect_macro_adr_filter,
    detect_opening_range_breakout,
    detect_session_continuation,
)
from xauusd_trading.strategies.levels_geometry import (
    detect_dynamic_sr,
    detect_fibonacci_retracement,
    detect_gann_angles,
    detect_support_resistance,
    detect_trend_lines,
)
from xauusd_trading.strategies.models import OHLCVBar
from xauusd_trading.strategies.patterns_waves import (
    detect_breakout_patterns,
    detect_candlestick_patterns,
    detect_elliott_wave,
    detect_harmonic_patterns,
    detect_reversal_patterns,
)
from xauusd_trading.strategies.structure_smc import (
    detect_break_of_structure,
    detect_change_of_character,
    detect_fair_value_gap,
    detect_liquidity_stop_hunt,
    detect_market_structure,
    detect_order_blocks,
    detect_qml_pattern,
)
from xauusd_trading.strategies.suite_models import (
    DEFAULT_TIER_WEIGHTS,
    ChartOverlays,
    MarketRegime,
    SignalDirection,
    StrategySignal,
    StrategySuiteSnapshot,
    StrategyTier,
)

DetectorFn = Callable[..., StrategySignal]

# Exact 32-detector roster (default tier metadata documented per module)
STRATEGY_DETECTORS: dict[str, tuple[DetectorFn, StrategyTier]] = {
    # Module A — Institutional Sessions (5)
    "asian_range_sweep": (detect_asian_range_sweep, "A"),
    "session_continuation": (detect_session_continuation, "A"),
    "opening_range_breakout": (detect_opening_range_breakout, "A"),
    "institutional_levels": (detect_institutional_levels, "B"),
    "macro_adr_filter": (detect_macro_adr_filter, "B"),
    # Module B — Structure & SMC (7)
    "market_structure": (detect_market_structure, "B"),
    "break_of_structure": (detect_break_of_structure, "B"),
    "change_of_character": (detect_change_of_character, "B"),
    "fair_value_gap": (detect_fair_value_gap, "B"),
    "order_blocks": (detect_order_blocks, "B"),
    "liquidity_stop_hunt": (detect_liquidity_stop_hunt, "B"),
    "qml_pattern": (detect_qml_pattern, "B"),
    # Module C — Levels & Geometry (5)
    "fibonacci_retracement": (detect_fibonacci_retracement, "A"),
    "support_resistance": (detect_support_resistance, "C"),
    "dynamic_sr": (detect_dynamic_sr, "C"),
    "trend_lines": (detect_trend_lines, "C"),
    "gann_angles": (detect_gann_angles, "C"),
    # Module D — Patterns & Waves (5)
    "candlestick_patterns": (detect_candlestick_patterns, "C"),
    "breakout_patterns": (detect_breakout_patterns, "C"),
    "reversal_patterns": (detect_reversal_patterns, "C"),
    "elliott_wave": (detect_elliott_wave, "C"),
    "harmonic_patterns": (detect_harmonic_patterns, "C"),
    # Module E — Indicators & Volume (7)
    "volatility_squeeze": (detect_volatility_squeeze, "B"),
    "volume_indicators": (detect_volume_indicators, "B"),
    "cvd_orderflow_proxy": (detect_cvd_orderflow_proxy, "B"),
    "ma_mean_reversion": (detect_ma_mean_reversion, "C"),
    "momentum_trend": (detect_momentum_trend, "D"),
    "oscillators": (detect_oscillators, "D"),
    "divergences": (detect_divergences, "D"),
    # Module F — Alt Charts & Experimental (3)
    "heikin_ashi": (detect_heikin_ashi, "C"),
    "renko": (detect_renko, "C"),
    "moon_phases": (detect_moon_phases, "EXP"),
}

# Exact 6-agent strategy bucket mapping (preserving canonical names)
AGENT_STRATEGY_MAP: dict[str, list[str]] = {
    "Market Scanner": [
        "market_structure",
        "session_continuation",
        "macro_adr_filter",
        "heikin_ashi",
        "renko",
        "moon_phases",
    ],
    "Liquidity Agent": [
        "asian_range_sweep",
        "institutional_levels",
        "fair_value_gap",
        "order_blocks",
        "liquidity_stop_hunt",
        "qml_pattern",
        "break_of_structure",
        "change_of_character",
        "support_resistance",
    ],
    "Technical Agent": [
        "fibonacci_retracement",
        "opening_range_breakout",
        "volatility_squeeze",
        "ma_mean_reversion",
        "dynamic_sr",
        "trend_lines",
        "gann_angles",
        "breakout_patterns",
        "reversal_patterns",
        "elliott_wave",
        "harmonic_patterns",
        "momentum_trend",
    ],
    "Sentiment Agent": [
        "volume_indicators",
        "cvd_orderflow_proxy",
        "oscillators",
        "divergences",
    ],
    "Execution Agent": [
        "candlestick_patterns",
    ],
}

TIER_D_LAGGING = {"momentum_trend", "oscillators", "divergences"}
SR_CORROBORATORS = {
    "order_blocks",
    "fair_value_gap",
    "institutional_levels",
    "liquidity_stop_hunt",
    "asian_range_sweep",
}


def detect_market_regime(
    bars: Sequence[OHLCVBar],
    *,
    context: dict[str, Any] | None = None,
    signals_by_name: dict[str, StrategySignal] | None = None,
) -> MarketRegime:
    """Classify active market regime deterministically from bars, squeeze, and session."""
    if signals_by_name:
        sq = signals_by_name.get("volatility_squeeze")
        if sq and sq.direction != "NEUTRAL":
            return "breakout"
        ms = signals_by_name.get("market_structure")
        if ms and ms.direction != "NEUTRAL":
            # Check session killzone override only when session continuation is active
            sc = signals_by_name.get("session_continuation")
            if sc and sc.direction != "NEUTRAL" and sc.confidence >= 0.75:
                return "session"
            return "trending"

    if len(bars) >= 16:
        closes = [b.close for b in bars]
        sma = sma_series(closes, 14)
        atr = atr_series(bars, 14)[-1]
        net_move = abs(bars[-1].close - bars[-min(len(bars), 16)].close)
        if net_move >= 2.2 * atr:
            return "trending"
        if len(sma) >= 6 and abs(sma[-1] - sma[-6]) < 0.6 * atr:
            return "ranging"

    ctx = context or {}
    session = str((ctx.get("market_context") or {}).get("session", ""))
    if session in ("London", "Overlap", "NY"):
        return "session"
    return "ranging"


def _regime_multiplier(sig: StrategySignal, regime: MarketRegime) -> float:
    if sig.tier == "EXP":
        return 1.0
    if regime == "trending":
        if sig.name in ("market_structure", "break_of_structure", "session_continuation", "fibonacci_retracement", "cvd_orderflow_proxy", "trend_lines", "dynamic_sr"):
            return 1.25
        if sig.name in ("oscillators", "ma_mean_reversion"):
            return 0.65
    elif regime == "ranging":
        if sig.name in ("asian_range_sweep", "oscillators", "ma_mean_reversion", "support_resistance", "order_blocks", "liquidity_stop_hunt"):
            return 1.30
        if sig.name in ("break_of_structure", "momentum_trend", "opening_range_breakout"):
            return 0.75
    elif regime == "breakout":
        if sig.name in ("opening_range_breakout", "volatility_squeeze", "volume_indicators", "breakout_patterns", "change_of_character"):
            return 1.30
    elif regime == "session":
        if sig.name in ("asian_range_sweep", "session_continuation", "opening_range_breakout", "institutional_levels"):
            return 1.30
    return 1.0


def _load_env_overrides() -> dict[str, dict[str, Any]]:
    overrides: dict[str, dict[str, Any]] = {}
    raw = os.environ.get("STRATEGY_OVERRIDES_JSON", "").strip()
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                overrides.update(parsed)
        except Exception:
            pass
    moon_w = os.environ.get("MOON_PHASES_WEIGHT", "").strip()
    if moon_w:
        try:
            overrides.setdefault("moon_phases", {})["weight"] = max(0.0, float(moon_w))
        except ValueError:
            pass
    return overrides


def _build_overlays(signals: dict[str, StrategySignal]) -> ChartOverlays:
    ar = signals.get("asian_range_sweep")
    il = signals.get("institutional_levels")
    fib = signals.get("fibonacci_retracement")
    fvg = signals.get("fair_value_gap")
    ob = signals.get("order_blocks")
    vol = signals.get("volume_indicators")
    sq = signals.get("volatility_squeeze")
    return ChartOverlays(
        asian_high=ar.key_levels.get("asian_high") if ar else None,
        asian_low=ar.key_levels.get("asian_low") if ar else None,
        pdh=il.key_levels.get("pdh") if il else None,
        pdl=il.key_levels.get("pdl") if il else None,
        poc=(il.key_levels.get("poc") if il else None) or (ar.key_levels.get("poc") if ar else None),
        weekly_open=il.key_levels.get("weekly_open") if il else None,
        fib_382=fib.key_levels.get("fib_382") if fib else None,
        fib_500=fib.key_levels.get("fib_500") if fib else None,
        fib_618=fib.key_levels.get("fib_618") if fib else None,
        fib_650=fib.key_levels.get("fib_650") if fib else None,
        fvg_low=fvg.key_levels.get("fvg_low") if fvg else None,
        fvg_high=fvg.key_levels.get("fvg_high") if fvg else None,
        fvg_direction=(fvg.direction if fvg and fvg.direction in ("LONG", "SHORT") else None),
        ob_low=ob.key_levels.get("ob_low") if ob else None,
        ob_high=ob.key_levels.get("ob_high") if ob else None,
        ob_direction=(ob.direction if ob and ob.direction in ("LONG", "SHORT") else None),
        vwap=vol.key_levels.get("vwap") if vol else None,
        bb_upper=sq.key_levels.get("bb_upper") if sq else None,
        bb_lower=sq.key_levels.get("bb_lower") if sq else None,
        bb_squeeze=bool(sq and sq.key_levels.get("squeezed", 0.0) >= 1.0),
    )


def _find_structural_sl_anchor(
    dominant_dir: SignalDirection,
    signals: dict[str, StrategySignal],
) -> float | None:
    if dominant_dir == "NEUTRAL":
        return None
    for name in ("order_blocks", "asian_range_sweep", "liquidity_stop_hunt", "fibonacci_retracement", "support_resistance"):
        sig = signals.get(name)
        if sig and sig.direction == dominant_dir and "sl_anchor" in sig.key_levels:
            return sig.key_levels["sl_anchor"]
    return None


class InstitutionalStrategyRegistry:
    """Runs all 32 XAU/USD detectors with regime weighting and anti-overload guardrails."""

    def __init__(
        self,
        *,
        overrides: dict[str, dict[str, Any]] | None = None,
        overrides_json: str | None = None,
        moon_phases_weight: float | None = None,
    ) -> None:
        self.overrides: dict[str, dict[str, Any]] = _load_env_overrides()
        if overrides_json and overrides_json.strip():
            try:
                parsed = json.loads(overrides_json)
                if isinstance(parsed, dict):
                    for k, v in parsed.items():
                        if isinstance(v, dict):
                            self.overrides.setdefault(k, {}).update(v)
            except Exception:
                pass
        if moon_phases_weight is not None:
            self.overrides.setdefault("moon_phases", {})["weight"] = max(0.0, float(moon_phases_weight))
        if overrides:
            for k, v in overrides.items():
                self.overrides.setdefault(k, {}).update(v)

    def _effective_config(self, name: str, tier: StrategyTier) -> tuple[bool, float]:
        cfg = self.overrides.get(name, {})
        enabled = bool(cfg.get("enabled", True))
        weight = float(cfg.get("weight", DEFAULT_TIER_WEIGHTS[tier]))
        return enabled, max(0.0, weight)

    def evaluate(
        self,
        bars: Sequence[OHLCVBar],
        *,
        context: dict[str, Any] | None = None,
        timeframe: str = "M15",
        timestamp_utc: str | None = None,
        force_regime: MarketRegime | None = None,
    ) -> StrategySuiteSnapshot:
        ctx = dict(context or {})
        ctx.setdefault("timeframe", timeframe)
        ts = timestamp_utc or (bars[-1].timestamp if bars else datetime.now(timezone.utc).isoformat())

        signals_by_name: dict[str, StrategySignal] = {}
        ordered_signals: list[StrategySignal] = []

        for name, (fn, tier) in STRATEGY_DETECTORS.items():
            enabled, weight = self._effective_config(name, tier)
            sig = fn(bars, context=ctx, weight=weight, enabled=enabled)
            signals_by_name[name] = sig
            ordered_signals.append(sig)

        # S&R Trap Filter: penalize standalone intraday support_resistance lacking Tier A/B confluence
        sr_trap_penalized = False
        sr_sig = signals_by_name.get("support_resistance")
        if sr_sig and sr_sig.enabled and sr_sig.direction in ("LONG", "SHORT"):
            corroborated = any(
                signals_by_name[c_name].enabled
                and signals_by_name[c_name].direction == sr_sig.direction
                and signals_by_name[c_name].confidence >= 0.40
                for c_name in SR_CORROBORATORS
                if c_name in signals_by_name
            )
            if not corroborated:
                sr_trap_penalized = True
                sr_sig = sr_sig.model_copy(
                    update={
                        "confidence": round(sr_sig.confidence * 0.5, 2),
                        "weight": round(sr_sig.weight * 0.5, 3),
                        "reason": sr_sig.reason + " [TRAP FILTER: penalized — no OB/FVG/POC/Sweep confluence]",
                    }
                )
                signals_by_name["support_resistance"] = sr_sig
                ordered_signals = [sr_sig if s.name == "support_resistance" else s for s in ordered_signals]

        regime: MarketRegime = force_regime or detect_market_regime(
            bars, context=ctx, signals_by_name=signals_by_name
        )

        # Weighted directional confluence scoring
        long_score = 0.0
        short_score = 0.0
        total_weight = 0.0
        active_ab_long = 0
        active_ab_short = 0

        for sig in ordered_signals:
            if not sig.enabled or sig.weight <= 0.0 or sig.direction == "NEUTRAL":
                continue
            eff_w = sig.weight * _regime_multiplier(sig, regime)
            contrib = eff_w * sig.confidence
            total_weight += eff_w
            if sig.direction == "LONG":
                long_score += contrib
                if sig.tier in ("A", "B"):
                    active_ab_long += 1
            else:
                short_score += contrib
                if sig.tier in ("A", "B"):
                    active_ab_short += 1

        # Anti-Indicator-Overload Guardrail: Tier D lagging indicators can NEVER trigger alone
        anti_overload_blocked = False
        net_raw = (long_score - short_score) / max(total_weight, 1e-6) if total_weight > 0 else 0.0
        if net_raw > 0.12:
            raw_dir: SignalDirection = "LONG"
            agreeing_ab = active_ab_long
        elif net_raw < -0.12:
            raw_dir = "SHORT"
            agreeing_ab = active_ab_short
        else:
            raw_dir = "NEUTRAL"
            agreeing_ab = max(active_ab_long, active_ab_short)

        tier_d_firing = any(
            signals_by_name[d_name].enabled and signals_by_name[d_name].direction != "NEUTRAL"
            for d_name in TIER_D_LAGGING
            if d_name in signals_by_name
        )
        if raw_dir != "NEUTRAL" and agreeing_ab == 0 and tier_d_firing:
            anti_overload_blocked = True
            dominant_dir: SignalDirection = "NEUTRAL"
            confluence_score = 0.0
            weighted_conf = 0.0
        elif raw_dir != "NEUTRAL":
            dominant_dir = raw_dir
            confluence_score = round(max(-1.0, min(1.0, net_raw)), 3)
            weighted_conf = round(min(1.0, abs(net_raw)), 2)
        else:
            dominant_dir = "NEUTRAL"
            confluence_score = round(max(-1.0, min(1.0, net_raw)), 3)
            weighted_conf = 0.0

        # Check Execution Agent entry trigger confirmation (candlestick / BOS / ORB)
        trigger_sources: list[str] = []
        if dominant_dir in ("LONG", "SHORT"):
            for t_name in ("candlestick_patterns", "break_of_structure", "opening_range_breakout"):
                t_sig = signals_by_name.get(t_name)
                if t_sig and t_sig.enabled and t_sig.direction == dominant_dir and t_sig.confidence >= 0.45:
                    trigger_sources.append(t_name)

        adr_sig = signals_by_name.get("macro_adr_filter")
        adr_warn = bool(adr_sig and adr_sig.key_levels.get("adr_exhausted", 0.0) >= 1.0)
        sl_anchor = _find_structural_sl_anchor(dominant_dir, signals_by_name)

        if anti_overload_blocked:
            summary = "Anti-overload guardrail BLOCKED Tier D-only lagging indicators (no agreeing Tier A/B signal)."
        else:
            summary = (
                f"32-strategy suite [{regime}]: dir={dominant_dir} conf={weighted_conf:.2f} "
                f"(score={confluence_score:+.2f}, A/B={agreeing_ab}, trigger={len(trigger_sources) > 0}"
                f"{', ADR-WARN' if adr_warn else ''}{', SR-TRAP' if sr_trap_penalized else ''})."
            )

        return StrategySuiteSnapshot(
            timestamp_utc=ts,
            timeframe=timeframe,
            active_regime=regime,
            dominant_direction=dominant_dir,
            confluence_score=confluence_score,
            weighted_confidence=weighted_conf,
            agreeing_ab_count=agreeing_ab,
            anti_overload_blocked=anti_overload_blocked,
            adr_exhaustion_warning=adr_warn,
            sr_trap_penalized=sr_trap_penalized,
            entry_trigger_confirmed=len(trigger_sources) > 0,
            entry_trigger_sources=trigger_sources,
            structural_sl_anchor=sl_anchor,
            signals=ordered_signals,
            overlays=_build_overlays(signals_by_name),
            agent_buckets=AGENT_STRATEGY_MAP,
            summary=summary,
        )


def extract_agent_strategy_summary(
    strategy_suite: dict[str, Any] | None,
    agent_name: str,
) -> dict[str, Any] | None:
    """Return compact per-agent bucket signals from a serialized StrategySuiteSnapshot."""
    if not isinstance(strategy_suite, dict):
        return None
    bucket_names = AGENT_STRATEGY_MAP.get(agent_name, [])
    raw_signals = strategy_suite.get("signals")
    if not isinstance(raw_signals, list):
        return None
    signals = [
        {
            "name": s["name"],
            "tier": s.get("tier"),
            "direction": s.get("direction"),
            "confidence": s.get("confidence"),
        }
        for s in raw_signals
        if isinstance(s, dict) and s.get("name") in bucket_names
    ]
    return {
        "agent": agent_name,
        "active_regime": strategy_suite.get("active_regime"),
        "dominant_direction": strategy_suite.get("dominant_direction"),
        "signals": signals,
    }
