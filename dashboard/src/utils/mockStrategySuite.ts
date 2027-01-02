import type {
  MarketRegimeType,
  StrategyCategory,
  StrategyDirection,
  StrategyRegimeFit,
  StrategySignalItem,
  StrategySuiteState,
  StrategyTier,
} from "../types/trading";

interface StrategyMeta {
  name: string;
  category: StrategyCategory;
  tier: StrategyTier;
  regime_fit: StrategyRegimeFit;
  weight: number;
  baseReason: string;
}

const ROSTER: StrategyMeta[] = [
  // Module A — Institutional Sessions (5)
  { name: "asian_range_sweep", category: "INSTITUTIONAL", tier: "A", regime_fit: "session", weight: 1.5, baseReason: "Asian 00–07 UTC low swept with rejection close back inside box." },
  { name: "session_continuation", category: "INSTITUTIONAL", tier: "A", regime_fit: "session", weight: 1.5, baseReason: "H4 bullish bias aligned with M5 BOS during NY Overlap." },
  { name: "opening_range_breakout", category: "INSTITUTIONAL", tier: "A", regime_fit: "breakout", weight: 1.5, baseReason: "First 30m London/NY ORB broken on 1.7x average volume." },
  { name: "institutional_levels", category: "INSTITUTIONAL", tier: "B", regime_fit: "macro", weight: 1.2, baseReason: "Reclaiming Weekly Open & Session Volume Profile POC." },
  { name: "macro_adr_filter", category: "INSTITUTIONAL", tier: "B", regime_fit: "macro", weight: 1.2, baseReason: "DXY -0.42% / US10Y yields softer; Asian range 42% of ADR." },
  // Module B — Structure & SMC (7)
  { name: "market_structure", category: "SMC", tier: "B", regime_fit: "trending", weight: 1.2, baseReason: "Confirmed HH/HL swing structure across M15/H1." },
  { name: "break_of_structure", category: "SMC", tier: "B", regime_fit: "trending", weight: 1.2, baseReason: "Bullish BOS close above prior M15 swing high." },
  { name: "change_of_character", category: "SMC", tier: "B", regime_fit: "breakout", weight: 1.2, baseReason: "No opposing CHoCH against active HTF structure." },
  { name: "fair_value_gap", category: "SMC", tier: "B", regime_fit: "trending", weight: 1.2, baseReason: "Unfilled 3-candle bullish imbalance zone below spot." },
  { name: "order_blocks", category: "SMC", tier: "B", regime_fit: "ranging", weight: 1.2, baseReason: "Demand OB holding prior to impulsive displacement." },
  { name: "liquidity_stop_hunt", category: "SMC", tier: "B", regime_fit: "session", weight: 1.2, baseReason: "SSL wick sweep >= 60% rejection closing inside range." },
  { name: "qml_pattern", category: "SMC", tier: "B", regime_fit: "ranging", weight: 1.2, baseReason: "Monitoring left-shoulder Quasimodo retest zone." },
  // Module C — Levels & Geometry (5)
  { name: "fibonacci_retracement", category: "LEVELS", tier: "A", regime_fit: "trending", weight: 1.5, baseReason: "0.618–0.65 Golden Pocket pullback held (H1/M15 confluence)." },
  { name: "support_resistance", category: "LEVELS", tier: "C", regime_fit: "ranging", weight: 0.5, baseReason: "Horizontal demand zone corroborated by Bullish OB & POC." },
  { name: "dynamic_sr", category: "LEVELS", tier: "C", regime_fit: "trending", weight: 0.5, baseReason: "Price respecting rising EMA-20 / EMA-50 dynamic band." },
  { name: "trend_lines", category: "LEVELS", tier: "C", regime_fit: "trending", weight: 0.5, baseReason: "Ascending diagonal swing support retest holding." },
  { name: "gann_angles", category: "LEVELS", tier: "C", regime_fit: "trending", weight: 0.5, baseReason: "Trading above 1x1 scaled price-time equilibrium angle." },
  // Module D — Patterns & Waves (5)
  { name: "candlestick_patterns", category: "PATTERNS", tier: "C", regime_fit: "ranging", weight: 0.5, baseReason: "Bullish engulfing rejection candle confirmed at trigger." },
  { name: "breakout_patterns", category: "PATTERNS", tier: "C", regime_fit: "breakout", weight: 0.5, baseReason: "Symmetrical triangle break confirmed by volume surge." },
  { name: "reversal_patterns", category: "PATTERNS", tier: "C", regime_fit: "ranging", weight: 0.5, baseReason: "Double bottom neckline retest active." },
  { name: "elliott_wave", category: "PATTERNS", tier: "C", regime_fit: "trending", weight: 0.5, baseReason: "Wave 4 pullback respected 0.382–0.50 retracement rules." },
  { name: "harmonic_patterns", category: "PATTERNS", tier: "C", regime_fit: "ranging", weight: 0.5, baseReason: "Scanning XABCD Fibonacci ratios (Bat/Butterfly/Crab)." },
  // Module E — Indicators & Volume (7)
  { name: "volatility_squeeze", category: "INDICATORS", tier: "B", regime_fit: "breakout", weight: 1.2, baseReason: "Bollinger bandwidth compressed prior to upward release." },
  { name: "volume_indicators", category: "INDICATORS", tier: "B", regime_fit: "breakout", weight: 1.2, baseReason: "Volume 1.6x avg · spot holding above intraday VWAP." },
  { name: "cvd_orderflow_proxy", category: "INDICATORS", tier: "B", regime_fit: "trending", weight: 1.2, baseReason: "Positive candle-approximated CVD accumulation delta." },
  { name: "ma_mean_reversion", category: "INDICATORS", tier: "C", regime_fit: "ranging", weight: 0.5, baseReason: "Price +0.7 ATR above EMA-50 (healthy, not overextended)." },
  { name: "momentum_trend", category: "INDICATORS", tier: "D", regime_fit: "trending", weight: 0.2, baseReason: "MACD bullish cross & Supertrend aligned upward." },
  { name: "oscillators", category: "INDICATORS", tier: "D", regime_fit: "ranging", weight: 0.2, baseReason: "RSI-14 at 58 · Stochastic mid-range momentum." },
  { name: "divergences", category: "INDICATORS", tier: "D", regime_fit: "ranging", weight: 0.2, baseReason: "No regular bearish RSI/MACD divergence detected." },
  // Module F — Alt Charts & Experimental (3)
  { name: "heikin_ashi", category: "ALT", tier: "C", regime_fit: "trending", weight: 0.5, baseReason: "Consecutive bullish Heikin Ashi bodies (filter only)." },
  { name: "renko", category: "ALT", tier: "C", regime_fit: "trending", weight: 0.5, baseReason: "ATR Renko bricks printing green continuation (filter only)." },
  { name: "moon_phases", category: "ALT", tier: "EXP", regime_fit: "macro", weight: 0.0, baseReason: "Waning Crescent lunar cycle · telemetry only (weight 0.0)." },
];

export function buildMockStrategySuite(
  mid: number,
  options?: {
    regime?: MarketRegimeType;
    bias?: StrategyDirection;
    adrWarning?: boolean;
    srTrap?: boolean;
    antiOverload?: boolean;
    bbSqueeze?: boolean;
  }
): StrategySuiteState {
  const regime: MarketRegimeType = options?.regime ?? "session";
  const bias: StrategyDirection = options?.bias ?? "LONG";
  const adrWarning = options?.adrWarning ?? false;
  const srTrap = options?.srTrap ?? false;
  const antiOverload = options?.antiOverload ?? false;
  const bbSqueeze = options?.bbSqueeze ?? true;

  const r = (v: number) => Number(v.toFixed(2));
  const asianHigh = r(mid + 3.4);
  const asianLow = r(mid - 6.8);
  const pdh = r(mid + 12.2);
  const pdl = r(mid - 11.4);
  const poc = r(mid - 1.6);
  const weeklyOpen = r(mid - 4.2);

  const signals: StrategySignalItem[] = ROSTER.map((meta, idx) => {
    let direction: StrategyDirection = "NEUTRAL";
    let confidence = 0.0;
    let reason = meta.baseReason;
    let weight = meta.weight;

    if (antiOverload) {
      if (meta.tier === "D") {
        direction = "LONG";
        confidence = 0.78;
        reason = "Lagging indicator bullish — awaiting Tier A/B confluence.";
      }
    } else if (meta.tier === "EXP") {
      direction = "NEUTRAL";
      confidence = 0.0;
    } else if (bias === "LONG") {
      if (idx % 4 === 3 && meta.name !== "candlestick_patterns") {
        direction = "NEUTRAL";
        confidence = 0.28;
      } else {
        direction = idx % 11 === 5 ? "SHORT" : "LONG";
        confidence = Number((meta.tier === "A" ? 0.78 : meta.tier === "B" ? 0.71 : 0.62 - (idx % 3) * 0.05).toFixed(2));
      }
    } else if (bias === "SHORT") {
      if (idx % 4 === 2) {
        direction = "NEUTRAL";
        confidence = 0.25;
      } else {
        direction = idx % 9 === 4 ? "LONG" : "SHORT";
        confidence = Number((meta.tier === "A" ? 0.74 : meta.tier === "B" ? 0.68 : 0.56).toFixed(2));
      }
    } else {
      direction = idx % 5 === 0 ? "LONG" : idx % 5 === 1 ? "SHORT" : "NEUTRAL";
      confidence = direction === "NEUTRAL" ? 0.2 : 0.45;
    }

    if (meta.name === "macro_adr_filter" && adrWarning) {
      reason = "WARNING: Asian range 61% of ADR — London reversal risk elevated.";
      confidence = 0.64;
    }
    if (meta.name === "support_resistance" && srTrap) {
      reason += " [TRAP FILTER: penalized — no OB/FVG/POC/Sweep confluence]";
      confidence = Number((confidence * 0.5).toFixed(2));
      weight = Number((weight * 0.5).toFixed(2));
    }

    let keyLevels: Record<string, number> = {};
    if (meta.name === "asian_range_sweep") {
      keyLevels = { asian_high: asianHigh, asian_low: asianLow, poc };
    } else if (meta.name === "institutional_levels") {
      keyLevels = { pdh, pdl, poc, weekly_open: weeklyOpen };
    } else if (meta.name === "macro_adr_filter") {
      keyLevels = { adr_exhausted: adrWarning ? 1.0 : 0.0 };
    }

    return {
      name: meta.name,
      category: meta.category,
      tier: meta.tier,
      regime_fit: meta.regime_fit,
      direction,
      confidence,
      key_levels: keyLevels,
      reason,
      enabled: true,
      weight,
    };
  });

  const agreeingAb = signals.filter(
    (s) => (s.tier === "A" || s.tier === "B") && s.direction === bias && bias !== "NEUTRAL"
  ).length;
  const score = antiOverload ? 0.0 : bias === "LONG" ? 0.62 : bias === "SHORT" ? -0.54 : 0.04;

  return {
    timestamp_utc: new Date().toISOString(),
    timeframe: "M15",
    active_regime: regime,
    dominant_direction: antiOverload ? "NEUTRAL" : bias,
    confluence_score: score,
    weighted_confidence: antiOverload ? 0.0 : Math.abs(score),
    agreeing_ab_count: agreeingAb,
    anti_overload_blocked: antiOverload,
    adr_exhaustion_warning: adrWarning,
    sr_trap_penalized: srTrap,
    entry_trigger_confirmed: !antiOverload && bias !== "NEUTRAL",
    entry_trigger_sources:
      !antiOverload && bias !== "NEUTRAL"
        ? ["candlestick_patterns", "break_of_structure", "opening_range_breakout"]
        : [],
    structural_sl_anchor: r(mid - 5.7),
    signals,
    overlays: {
      asian_high: asianHigh,
      asian_low: asianLow,
      pdh,
      pdl,
      poc,
      weekly_open: weeklyOpen,
      fib_382: r(mid + 1.8),
      fib_500: r(mid - 0.6),
      fib_618: r(mid - 3.0),
      fib_650: r(mid - 3.8),
      fvg_low: r(mid - 5.2),
      fvg_high: r(mid - 2.6),
      fvg_direction: bias === "SHORT" ? "SHORT" : "LONG",
      ob_low: r(mid - 8.4),
      ob_high: r(mid - 5.8),
      ob_direction: bias === "SHORT" ? "SHORT" : "LONG",
      vwap: r(mid - 1.1),
      bb_upper: r(mid + 5.6),
      bb_lower: r(mid - 5.1),
      bb_squeeze: bbSqueeze,
    },
    summary: antiOverload
      ? "Anti-overload guardrail BLOCKED Tier D-only lagging indicators."
      : `32-strategy suite [${regime}]: dir=${bias} conf=${Math.abs(score).toFixed(2)} (A/B=${agreeingAb}).`,
  };
}
