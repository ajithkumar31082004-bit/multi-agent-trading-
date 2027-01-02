import { useEffect, useMemo, useRef, useState } from "react";
import {
  Crosshair,
  Eye,
  EyeOff,
  Pause,
  Play,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import type {
  AgentState,
  ExecutionOrderState,
  MarketTick,
  StrategySuiteState,
  VetoGateState,
} from "../types/trading";
import {
  applyTickToCandles,
  buildInitialCandles,
  type CandlePoint,
} from "../utils/candleSeries";
import {
  AGENT_PALETTES,
  AgentAvatar,
  resolveEffectiveRing,
} from "./AgentAvatar";

interface AgentChartStageProps {
  agents: AgentState[];
  vetoGate: VetoGateState;
  marketTick: MarketTick | null;
  executionOrders: ExecutionOrderState[];
  riskPlan: Record<string, unknown> | null;
  strategySuite?: StrategySuiteState | null;
  selectedAgentId: string | null;
  onSelectAgent: (id: string | null) => void;
  mockMode: boolean;
  calmMode?: boolean;
  onToggleCalmMode?: () => void;
}

const VB_W = 960;
const VB_H = 440;
const PAD_LEFT = 16;
const AXIS_RIGHT_W = 74;
const PLOT_RIGHT = VB_W - AXIS_RIGHT_W; // 886
const CANDLE_ZONE_RIGHT = 640; // Reserve x=640..886 for animated trajectories & exec/risk avatars
const PLOT_TOP = 38;
const PLOT_BOTTOM = 318;
const PLOT_H = PLOT_BOTTOM - PLOT_TOP; // 280
const SUB_TOP = 344;
const SUB_BOTTOM = 414;
const SUB_H = SUB_BOTTOM - SUB_TOP; // 70

function clamp(v: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, v));
}

function getPreferredReducedMotion(): boolean {
  if (typeof window === "undefined" || !window.matchMedia) return false;
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function deriveSentimentPolarity(agents: AgentState[]): number {
  const sent = agents.find((a) => a.id === "sentiment");
  if (!sent) return 0.15;
  const conf = typeof sent.confidence === "number" ? sent.confidence : 0.55;
  if (sent.status === "SIGNAL_LONG" || sent.status === "APPROVED") return conf * 0.85;
  if (sent.status === "SIGNAL_SHORT" || sent.status === "VETOED") return -conf * 0.85;
  return 0.05;
}

function extractPriceFromMessage(msg: string, regex: RegExp): number | null {
  const m = msg.match(regex);
  if (!m || !m[1]) return null;
  const val = Number(m[1]);
  return Number.isFinite(val) && val > 1000 ? val : null;
}

function buildShortCallout(
  agent: AgentState,
  marketTick: MarketTick | null,
  vetoGate: VetoGateState,
  latestOrder: ExecutionOrderState | null,
  bslLevel: number
): string {
  const conf =
    typeof agent.confidence === "number"
      ? `${Math.round(agent.confidence * 100)}%`
      : null;

  switch (agent.id) {
    case "market_scanner": {
      if (agent.status === "VETOED" && vetoGate.ruleId === "SPREAD_LIQUIDITY_VETO") {
        const sp = extractPriceFromMessage(agent.lastMessage, /spread=([\d.]+)p/i);
        return sp !== null
          ? `Spread ${sp.toFixed(1)}p · VETO`
          : `Spread spike · VETO`;
      }
      if (agent.status === "VETOED") return "News blackout · VETO";
      if (marketTick) {
        return `Spread ${marketTick.spread.toFixed(1)}p · ${marketTick.source}`;
      }
      if (agent.status === "ANALYZING") return "Scanning M15/H1…";
      return agent.status === "APPROVED" ? "Spread OK · Overlap" : "Awaiting tick";
    }
    case "liquidity": {
      if (agent.status === "VETOED") return "Stop-hunt risk · VETO";
      if (agent.status === "SIGNAL_LONG") return `BSL ${bslLevel.toFixed(1)}${conf ? ` · ${conf}` : ""}`;
      if (agent.status === "SIGNAL_SHORT") return `SSL sweep${conf ? ` · ${conf}` : ""}`;
      return "BSL/SSL idle";
    }
    case "technical": {
      if (agent.status === "SIGNAL_LONG") return `EMA confluence${conf ? ` · ${conf}` : ""}`;
      if (agent.status === "SIGNAL_SHORT") return `Bearish CHoCH${conf ? ` · ${conf}` : ""}`;
      if (agent.status === "ANALYZING") return "Checking MTF…";
      return "MTF idle";
    }
    case "sentiment": {
      const dxyMatch = agent.lastMessage.match(/DXY\s*([+-]?[\d.]+%)/i);
      if (dxyMatch && dxyMatch[1]) {
        return `DXY ${dxyMatch[1]}${conf ? ` · ${conf}` : ""}`;
      }
      if (agent.status === "SIGNAL_LONG") return `Dovish flow${conf ? ` · ${conf}` : ""}`;
      if (agent.status === "SIGNAL_SHORT") return `Hawkish bias${conf ? ` · ${conf}` : ""}`;
      return "Macro neutral";
    }
    case "risk": {
      if (agent.status === "VETOED") return "Risk limit · VETO";
      if (latestOrder && latestOrder.brokerStatus === "FILLED" && typeof latestOrder.atrBufferUsd === "number") {
        const rr = typeof latestOrder.rrRatio === "number" ? ` · 1:${latestOrder.rrRatio.toFixed(1)}` : "";
        return `ATR ±$${latestOrder.atrBufferUsd.toFixed(2)}${rr}`;
      }
      if (agent.lastMessage.toLowerCase().includes("skipped")) return "Skipped (pre-risk)";
      return "1% cap · 1:2 R:R";
    }
    case "execution": {
      if (vetoGate.status === "VETOED" || agent.status === "VETOED") {
        return "HALTED · NO_TRADE";
      }
      if (latestOrder && (latestOrder.brokerStatus === "FILLED" || latestOrder.brokerStatus === "ACCEPTED")) {
        const price = typeof latestOrder.entry === "number" ? ` @ ${latestOrder.entry.toFixed(2)}` : "";
        return `${latestOrder.action} ${latestOrder.lotSize.toFixed(2)} lots${price}`;
      }
      return "Armed (paper)";
    }
    default:
      return agent.status;
  }
}

interface PlacedAvatar {
  agent: AgentState;
  x: number;
  y: number;
  anchorX: number;
  anchorY: number;
  callout: string;
  pillSide: "left" | "right" | "above" | "below";
}

export function AgentChartStage({
  agents,
  vetoGate,
  marketTick,
  executionOrders,
  riskPlan,
  strategySuite,
  selectedAgentId,
  onSelectAgent,
  mockMode,
  calmMode: calmModeProp,
  onToggleCalmMode,
}: AgentChartStageProps) {
  const [candles, setCandles] = useState<CandlePoint[]>(() => buildInitialCandles(2684.4, 34));
  const [showAgents, setShowAgents] = useState(true);
  const [localCalmMode, setLocalCalmMode] = useState<boolean>(getPreferredReducedMotion);
  const [followAgents, setFollowAgents] = useState(true);
  const [hoveredAgentId, setHoveredAgentId] = useState<string | null>(null);
  const [showAsianRange, setShowAsianRange] = useState(true);
  const [showInstLevels, setShowInstLevels] = useState(true);
  const [showGoldenPocket, setShowGoldenPocket] = useState(false);
  const [showFvgOb, setShowFvgOb] = useState(true);
  const [showVwapBb, setShowVwapBb] = useState(false);
  const lastCandleRollRef = useRef<number>(Date.now());
  const polarityRef = useRef<number>(0.15);
  const lastAppliedTickRef = useRef<MarketTick | null>(null);

  const calmMode = calmModeProp ?? localCalmMode;
  const toggleCalmMode = () => {
    if (onToggleCalmMode) {
      onToggleCalmMode();
    } else {
      setLocalCalmMode((v) => !v);
    }
  };

  // Keep latest sentiment polarity without re-running the marketTick effect on agent events
  useEffect(() => {
    polarityRef.current = deriveSentimentPolarity(agents);
  }, [agents]);

  // Fold live / mock market ticks into rolling candlesticks (once per distinct tick)
  useEffect(() => {
    if (!marketTick || marketTick === lastAppliedTickRef.current) return;
    lastAppliedTickRef.current = marketTick;
    const now = Date.now();
    const rollIntervalMs = mockMode ? 1400 : 12_000;
    const shouldRoll = now - lastCandleRollRef.current >= rollIntervalMs;
    if (shouldRoll) {
      lastCandleRollRef.current = now;
    }
    const polarity = polarityRef.current;
    setCandles((prev) => applyTickToCandles(prev, marketTick, polarity, shouldRoll, 34));
  }, [marketTick, mockMode]);

  const latestOrder =
    executionOrders.length > 0 ? executionOrders[executionOrders.length - 1] ?? null : null;

  // Treat Execution Agent VETOED status as halted even during COOLDOWN recovery
  const executionHalted =
    vetoGate.status === "VETOED" ||
    agents.some((a) => a.id === "execution" && a.status === "VETOED");

  // Latest active filled order (used for TP/SL/Entry lines when not halted)
  const activeFilledOrder = useMemo(() => {
    if (executionHalted) return null;
    for (let i = executionOrders.length - 1; i >= 0; i -= 1) {
      const ord = executionOrders[i];
      if (
        ord &&
        (ord.brokerStatus === "FILLED" || ord.brokerStatus === "ACCEPTED") &&
        typeof ord.entry === "number"
      ) {
        return ord;
      }
    }
    return null;
  }, [executionOrders, executionHalted]);

  const lastCandle = candles[candles.length - 1] ?? {
    id: 0,
    timeLabel: "00:00",
    open: 2684.0,
    high: 2685.0,
    low: 2683.0,
    close: 2684.4,
    volume: 1000,
    ema: 2684.0,
    polarity: 0.2,
  };

  // Determine active price levels (Entry, ATR-buffered SL, TP, BSL/SSL swings)
  const levels = useMemo(() => {
    const recentSlice = followAgents ? candles.slice(-22) : candles;
    const swingHigh = Math.max(...recentSlice.map((c) => c.high), lastCandle.close + 2);
    const swingLow = Math.min(...recentSlice.map((c) => c.low), lastCandle.close - 2);

    const entry = activeFilledOrder?.entry ?? lastCandle.close;
    const sl =
      activeFilledOrder?.stopLoss ??
      (typeof riskPlan?.stop_loss === "number" ? riskPlan.stop_loss : lastCandle.close - 7.8);
    const tp =
      activeFilledOrder?.takeProfit ??
      (typeof riskPlan?.take_profit === "number" ? riskPlan.take_profit : lastCandle.close + 16.5);

    const liqAgent = agents.find((a) => a.id === "liquidity");
    const parsedBsl = liqAgent
      ? extractPriceFromMessage(liqAgent.lastMessage, /BSL[^0-9]*([\d]{4}\.[\d]+)/i)
      : null;
    const bsl = parsedBsl ?? Number((swingHigh + 1.8).toFixed(2));
    const ssl = Number((swingLow - 1.4).toFixed(2));

    const showProjections = !executionHalted;

    return { entry, sl, tp, bsl, ssl, swingHigh, swingLow, showProjections };
  }, [candles, followAgents, lastCandle.close, activeFilledOrder, riskPlan, agents, executionHalted]);

  // Compute chart price domain & coordinate mappers
  const chart = useMemo(() => {
    const visible = followAgents ? candles.slice(-22) : candles;
    const prices: number[] = [];
    for (const c of visible) {
      prices.push(c.high, c.low, c.ema);
    }
    prices.push(levels.bsl, levels.ssl);
    if (levels.showProjections) {
      prices.push(levels.entry, levels.sl);
      // Keep TP comfortably visible when Follow Agents is off, or gently padded when on
      if (!followAgents || Math.abs(levels.tp - levels.entry) <= 24) {
        prices.push(levels.tp);
      } else {
        prices.push(levels.entry + (levels.tp > levels.entry ? 15 : -15));
      }
    }

    const rawMin = Math.min(...prices);
    const rawMax = Math.max(...prices);
    const pad = Math.max(2.2, (rawMax - rawMin) * 0.14);
    const minP = rawMin - pad;
    const maxP = rawMax + pad;
    const span = Math.max(1, maxP - minP);

    const yForPrice = (p: number) =>
      clamp(PLOT_TOP + ((maxP - p) / span) * PLOT_H, PLOT_TOP + 2, PLOT_BOTTOM - 2);

    const count = Math.max(1, visible.length);
    const stepX = (CANDLE_ZONE_RIGHT - PAD_LEFT) / count;
    const xForIndex = (i: number) => PAD_LEFT + stepX * (i + 0.5);
    const bodyW = clamp(stepX * 0.62, 5, 16);

    const maxVol = Math.max(...visible.map((c) => c.volume), 1);

    const gridSteps = 5;
    const gridPrices = Array.from({ length: gridSteps }, (_, idx) =>
      maxP - (span / (gridSteps - 1)) * idx
    );

    const emaPath = visible
      .map((c, i) => `${i === 0 ? "M" : "L"}${xForIndex(i).toFixed(1)},${yForPrice(c.ema).toFixed(1)}`)
      .join(" ");

    const polarityPath = visible
      .map((c, i) => {
        const y = SUB_TOP + SUB_H * 0.5 - c.polarity * (SUB_H * 0.42);
        return `${i === 0 ? "M" : "L"}${xForIndex(i).toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");

    const latestX = xForIndex(visible.length - 1);
    const latestY = yForPrice(visible[visible.length - 1]?.close ?? levels.entry);

    // Find swing high candle index for Liquidity Agent anchoring
    let swingHighIdx = Math.max(0, visible.length - 12);
    let bestH = -Infinity;
    visible.forEach((c, i) => {
      if (i < visible.length - 3 && c.high > bestH) {
        bestH = c.high;
        swingHighIdx = i;
      }
    });

    const techIdx = Math.max(1, visible.length - 7);
    const sentIdx = Math.max(1, Math.floor(visible.length * 0.54));

    return {
      visible,
      minP,
      maxP,
      yForPrice,
      xForIndex,
      bodyW,
      maxVol,
      gridPrices,
      emaPath,
      polarityPath,
      latestX,
      latestY,
      swingHighIdx,
      techIdx,
      sentIdx,
    };
  }, [candles, followAgents, levels]);

  // Compute staggered positions for all 6 mascot avatars
  const placedAvatars: PlacedAvatar[] = useMemo(() => {
    const byId = new Map(agents.map((a) => [a.id, a]));
    const techCandle = chart.visible[chart.techIdx] ?? lastCandle;
    const sentCandle = chart.visible[chart.sentIdx] ?? lastCandle;
    const swingCandle = chart.visible[chart.swingHighIdx] ?? lastCandle;

    const entryY = chart.yForPrice(levels.entry);
    const slY = chart.yForPrice(levels.sl);
    const bslY = chart.yForPrice(levels.bsl);
    const latestX = chart.latestX;
    const latestY = chart.latestY;

    const configs: Array<{
      id: string;
      x: number;
      y: number;
      anchorX: number;
      anchorY: number;
      pillSide: PlacedAvatar["pillSide"];
    }> = [
      {
        id: "market_scanner",
        x: clamp(latestX - 6, 120, CANDLE_ZONE_RIGHT - 4),
        y: clamp(latestY - 52, 54, 210),
        anchorX: latestX,
        anchorY: latestY,
        pillSide: "above",
      },
      {
        id: "liquidity",
        x: clamp(chart.xForIndex(chart.swingHighIdx), 80, CANDLE_ZONE_RIGHT - 150),
        y: clamp(Math.min(bslY, chart.yForPrice(swingCandle.high)) - 12, 62, 165),
        anchorX: chart.xForIndex(chart.swingHighIdx),
        anchorY: chart.yForPrice(swingCandle.high),
        pillSide: chart.swingHighIdx > chart.visible.length / 2 ? "left" : "right",
      },
      {
        id: "technical",
        x: clamp(chart.xForIndex(chart.techIdx), 110, CANDLE_ZONE_RIGHT - 90),
        y: clamp(chart.yForPrice(techCandle.ema) + 46, 128, 286),
        anchorX: chart.xForIndex(chart.techIdx),
        anchorY: chart.yForPrice(techCandle.ema),
        pillSide: "left",
      },
      {
        id: "sentiment",
        x: clamp(chart.xForIndex(chart.sentIdx), 140, CANDLE_ZONE_RIGHT - 120),
        y: clamp(SUB_TOP + SUB_H * 0.5 - sentCandle.polarity * (SUB_H * 0.35), SUB_TOP + 20, SUB_BOTTOM - 20),
        anchorX: chart.xForIndex(chart.sentIdx),
        anchorY: SUB_TOP + SUB_H * 0.5 - sentCandle.polarity * (SUB_H * 0.42),
        pillSide: "right",
      },
      {
        id: "risk",
        x: PLOT_RIGHT - 158,
        y: clamp(slY, 178, PLOT_BOTTOM - 26),
        anchorX: PLOT_RIGHT - 158,
        anchorY: slY,
        pillSide: "left",
      },
      {
        id: "execution",
        x: PLOT_RIGHT - 56,
        y: clamp(entryY, 76, 250),
        anchorX: PLOT_RIGHT - 10,
        anchorY: entryY,
        pillSide: "left",
      },
    ];

    const out: PlacedAvatar[] = [];
    for (const cfg of configs) {
      const agent = byId.get(cfg.id);
      if (!agent) continue;
      out.push({
        agent,
        x: cfg.x,
        y: cfg.y,
        anchorX: cfg.anchorX,
        anchorY: cfg.anchorY,
        pillSide: cfg.pillSide,
        callout: buildShortCallout(agent, marketTick, vetoGate, latestOrder, levels.bsl),
      });
    }
    return out;
  }, [agents, chart, lastCandle, levels, marketTick, vetoGate, latestOrder]);

  const highlightedId = hoveredAgentId ?? selectedAgentId;
  const focusedPlaced =
    placedAvatars.find((p) => p.agent.id === highlightedId) ??
    placedAvatars.find((p) => vetoGate.status === "VETOED" && p.agent.status === "VETOED") ??
    placedAvatars.find((p) => p.agent.id === "execution") ??
    placedAvatars[0] ??
    null;

  const isVetoed = vetoGate.status === "VETOED";
  const tpY = chart.yForPrice(levels.tp);
  const entryY = chart.yForPrice(levels.entry);
  const slY = chart.yForPrice(levels.sl);
  const bslY = chart.yForPrice(levels.bsl);
  const sslY = chart.yForPrice(levels.ssl);

  return (
    <section
      aria-label="Live XAU/USD Candlestick Chart with AI Agent Avatars"
      data-motion={calmMode ? "calm" : "normal"}
      className={`overflow-hidden rounded-xl border bg-[#0b1120] transition-colors duration-300 ${
        isVetoed
          ? "border-rose-500/55 shadow-[0_0_28px_rgba(244,63,94,0.14)]"
          : "border-slate-800/90"
      }`}
    >
      {/* Chart Top Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/80 bg-slate-950/75 px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="flex items-center gap-1.5">
            <Sparkles className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
              XAU/USD Live Bot Stage
            </h2>
          </div>
          <span className="tabular-mono rounded border border-slate-800 bg-slate-900 px-1.5 py-0.5 text-[10px] text-slate-400">
            M15 · EMA-9 · BSL/SSL
          </span>
          <span className="tabular-mono text-xs font-semibold text-slate-100">
            {(marketTick ? (marketTick.bid + marketTick.ask) / 2 : lastCandle.close).toFixed(2)}
          </span>
          {mockMode && (
            <span className="rounded border border-amber-500/40 bg-amber-500/10 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-amber-300">
              Simulated Feed
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {isVetoed && (
            <span className="inline-flex items-center gap-1 rounded border border-rose-500/50 bg-rose-500/20 px-2 py-0.5 tabular-mono text-[10px] font-bold text-rose-200">
              <ShieldAlert className="h-3 w-3" aria-hidden="true" />
              HALTED · {vetoGate.ruleId ?? "VETO"}
            </span>
          )}
          {activeFilledOrder && (
            <span className="rounded border border-emerald-500/40 bg-emerald-500/15 px-2 py-0.5 tabular-mono text-[10px] font-bold text-emerald-300">
              {activeFilledOrder.action} {activeFilledOrder.lotSize.toFixed(2)} @{" "}
              {activeFilledOrder.entry?.toFixed(2)}
            </span>
          )}
        </div>
      </div>

      {/* Main Responsive Aspect-Locked Chart + Avatar Stage */}
      <div className="relative w-full aspect-[2/1] sm:aspect-[960/440] bg-[radial-gradient(circle_at_75%_20%,rgba(16,185,129,0.06),transparent_48%),radial-gradient(circle_at_25%_85%,rgba(56,189,248,0.05),transparent_46%)]">
        {/* SVG Candlestick + Indicator + Trajectory Layer */}
        <svg
          viewBox={`0 0 ${VB_W} ${VB_H}`}
          preserveAspectRatio="none"
          className="h-full w-full select-none"
          role="img"
          aria-label="XAU/USD candlestick chart with EMA, liquidity pools, and active trade trajectory"
        >
          <defs>
            <linearGradient id="bslZoneGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#a78bfa" stopOpacity="0.16" />
              <stop offset="100%" stopColor="#a78bfa" stopOpacity="0.02" />
            </linearGradient>
            <linearGradient id="sslZoneGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#a78bfa" stopOpacity="0.02" />
              <stop offset="100%" stopColor="#a78bfa" stopOpacity="0.14" />
            </linearGradient>
            <linearGradient id="emaGrad" x1="0" y1="0" x2="1" y2="0">
              <stop offset="0%" stopColor="#14b8a6" stopOpacity="0.35" />
              <stop offset="100%" stopColor="#2dd4bf" stopOpacity="0.95" />
            </linearGradient>
            <filter id="glowSoft" x="-30%" y="-30%" width="160%" height="160%">
              <feGaussianBlur stdDeviation="2.5" result="blur" />
              <feMerge>
                <feMergeNode in="blur" />
                <feMergeNode in="SourceGraphic" />
              </feMerge>
            </filter>
          </defs>

          {/* Horizontal Price Grid */}
          {chart.gridPrices.map((p, idx) => {
            const y = chart.yForPrice(p);
            return (
              <g key={idx}>
                <line
                  x1={PAD_LEFT}
                  y1={y}
                  x2={PLOT_RIGHT}
                  y2={y}
                  stroke="#1e293b"
                  strokeWidth="1"
                  strokeDasharray="3 5"
                />
                <text
                  x={PLOT_RIGHT + 8}
                  y={y + 4}
                  fill="#64748b"
                  fontSize="11"
                  fontFamily="JetBrains Mono, ui-monospace, monospace"
                >
                  {p.toFixed(2)}
                </text>
              </g>
            );
          })}

          {/* Sub-strip separator */}
          <line x1={PAD_LEFT} y1={SUB_TOP - 8} x2={PLOT_RIGHT} y2={SUB_TOP - 8} stroke="#1e293b" strokeWidth="1" />
          <text
            x={PAD_LEFT + 2}
            y={SUB_TOP + 6}
            fill="#64748b"
            fontSize="10"
            fontFamily="JetBrains Mono, ui-monospace, monospace"
          >
            VOL / SENTIMENT POLARITY
          </text>
          <line
            x1={PAD_LEFT}
            y1={SUB_TOP + SUB_H * 0.5}
            x2={CANDLE_ZONE_RIGHT}
            y2={SUB_TOP + SUB_H * 0.5}
            stroke="#334155"
            strokeDasharray="2 4"
            strokeWidth="1"
          />

          {/* Liquidity BSL / SSL Bands */}
          <rect
            x={PAD_LEFT}
            y={Math.max(PLOT_TOP, bslY - 10)}
            width={PLOT_RIGHT - PAD_LEFT}
            height={14}
            fill="url(#bslZoneGrad)"
          />
          <line
            x1={PAD_LEFT}
            y1={bslY}
            x2={PLOT_RIGHT}
            y2={bslY}
            stroke="#a78bfa"
            strokeOpacity="0.45"
            strokeDasharray="5 5"
            strokeWidth="1.2"
          />
          <text
            x={PAD_LEFT + 4}
            y={Math.max(PLOT_TOP + 12, bslY - 4)}
            fill="#c4b5fd"
            fontSize="10"
            opacity="0.8"
            fontFamily="JetBrains Mono, ui-monospace, monospace"
          >
            BSL {levels.bsl.toFixed(2)}
          </text>

          <rect
            x={PAD_LEFT}
            y={Math.min(PLOT_BOTTOM - 14, sslY - 4)}
            width={PLOT_RIGHT - PAD_LEFT}
            height={14}
            fill="url(#sslZoneGrad)"
          />
          <line
            x1={PAD_LEFT}
            y1={sslY}
            x2={PLOT_RIGHT}
            y2={sslY}
            stroke="#8b5cf6"
            strokeOpacity="0.4"
            strokeDasharray="5 5"
            strokeWidth="1.2"
          />
          <text
            x={PAD_LEFT + 4}
            y={Math.min(PLOT_BOTTOM - 4, sslY + 11)}
            fill="#a78bfa"
            fontSize="10"
            opacity="0.75"
            fontFamily="JetBrains Mono, ui-monospace, monospace"
          >
            SSL {levels.ssl.toFixed(2)}
          </text>

          {/* Optional Institutional 32-Strategy Overlays */}
          {(() => {
            const ov = strategySuite?.overlays;
            if (!ov) return null;
            const plotW = CANDLE_ZONE_RIGHT - PAD_LEFT;
            const inRange = (p: number | null | undefined): p is number =>
              typeof p === "number" && Number.isFinite(p) && p > 0;
            return (
              <g aria-label="Strategy Chart Overlays">
                {/* 1. Asian Range Box (00–07 UTC) */}
                {showAsianRange && inRange(ov.asian_high) && inRange(ov.asian_low) && (() => {
                  const yTop = chart.yForPrice(ov.asian_high);
                  const yBot = chart.yForPrice(ov.asian_low);
                  const boxH = Math.max(8, yBot - yTop);
                  return (
                    <g>
                      <rect
                        x={PAD_LEFT}
                        y={yTop}
                        width={Math.min(plotW * 0.44, plotW)}
                        height={boxH}
                        rx="3"
                        fill="#0ea5e9"
                        fillOpacity="0.09"
                        stroke="#38bdf8"
                        strokeOpacity="0.45"
                        strokeDasharray="4 3"
                        strokeWidth="1"
                      />
                      <text
                        x={PAD_LEFT + 6}
                        y={yTop + 11}
                        fill="#7dd3fc"
                        fontSize="9"
                        fontWeight="600"
                        fontFamily="JetBrains Mono, ui-monospace, monospace"
                      >
                        ASIA 00–07 UTC ({ov.asian_low.toFixed(1)}–{ov.asian_high.toFixed(1)})
                      </text>
                    </g>
                  );
                })()}

                {/* 2. PDH / PDL & Volume POC */}
                {showInstLevels && (
                  <g>
                    {inRange(ov.pdh) && (() => {
                      const y = chart.yForPrice(ov.pdh);
                      return (
                        <g>
                          <line x1={PAD_LEFT} y1={y} x2={PLOT_RIGHT} y2={y} stroke="#fbbf24" strokeOpacity="0.4" strokeDasharray="6 4" strokeWidth="1" />
                          <text x={PLOT_RIGHT - 4} y={Math.max(PLOT_TOP + 10, y - 3)} textAnchor="end" fill="#fcd34d" fontSize="9" fontFamily="JetBrains Mono, ui-monospace, monospace">
                            PDH {ov.pdh.toFixed(1)}
                          </text>
                        </g>
                      );
                    })()}
                    {inRange(ov.pdl) && (() => {
                      const y = chart.yForPrice(ov.pdl);
                      return (
                        <g>
                          <line x1={PAD_LEFT} y1={y} x2={PLOT_RIGHT} y2={y} stroke="#fbbf24" strokeOpacity="0.4" strokeDasharray="6 4" strokeWidth="1" />
                          <text x={PLOT_RIGHT - 4} y={Math.min(PLOT_BOTTOM - 3, y + 10)} textAnchor="end" fill="#fcd34d" fontSize="9" fontFamily="JetBrains Mono, ui-monospace, monospace">
                            PDL {ov.pdl.toFixed(1)}
                          </text>
                        </g>
                      );
                    })()}
                    {inRange(ov.poc) && (() => {
                      const y = chart.yForPrice(ov.poc);
                      return (
                        <g>
                          <line x1={PAD_LEFT} y1={y} x2={CANDLE_ZONE_RIGHT} y2={y} stroke="#f59e0b" strokeOpacity="0.55" strokeDasharray="2 3" strokeWidth="1.2" />
                          <text x={CANDLE_ZONE_RIGHT - 4} y={y - 3} textAnchor="end" fill="#fbbf24" fontSize="9" fontFamily="JetBrains Mono, ui-monospace, monospace">
                            POC {ov.poc.toFixed(1)}
                          </text>
                        </g>
                      );
                    })()}
                  </g>
                )}

                {/* 3. Fibonacci 0.618–0.65 Golden Pocket */}
                {showGoldenPocket && inRange(ov.fib_618) && inRange(ov.fib_650) && (() => {
                  const yA = chart.yForPrice(ov.fib_618);
                  const yB = chart.yForPrice(ov.fib_650);
                  const top = Math.min(yA, yB);
                  const h = Math.max(8, Math.abs(yB - yA));
                  return (
                    <g>
                      <rect x={PAD_LEFT + plotW * 0.25} y={top} width={plotW * 0.75} height={h} fill="#f59e0b" fillOpacity="0.14" stroke="#f59e0b" strokeOpacity="0.55" strokeWidth="1" />
                      <text x={CANDLE_ZONE_RIGHT - 6} y={top + h / 2 + 3} textAnchor="end" fill="#fde68a" fontSize="9" fontWeight="600" fontFamily="JetBrains Mono, ui-monospace, monospace">
                        0.618–0.65 GP ({ov.fib_618.toFixed(1)})
                      </text>
                      {inRange(ov.fib_500) && (
                        <line x1={PAD_LEFT + plotW * 0.25} y1={chart.yForPrice(ov.fib_500)} x2={CANDLE_ZONE_RIGHT} y2={chart.yForPrice(ov.fib_500)} stroke="#fbbf24" strokeOpacity="0.3" strokeDasharray="3 4" strokeWidth="1" />
                      )}
                      {inRange(ov.fib_382) && (
                        <line x1={PAD_LEFT + plotW * 0.25} y1={chart.yForPrice(ov.fib_382)} x2={CANDLE_ZONE_RIGHT} y2={chart.yForPrice(ov.fib_382)} stroke="#fbbf24" strokeOpacity="0.25" strokeDasharray="3 4" strokeWidth="1" />
                      )}
                    </g>
                  );
                })()}

                {/* 4. FVG / Order Block Zones */}
                {showFvgOb && (
                  <g>
                    {inRange(ov.ob_low) && inRange(ov.ob_high) && (() => {
                      const yTop = chart.yForPrice(ov.ob_high);
                      const yBot = chart.yForPrice(ov.ob_low);
                      const isShort = ov.ob_direction === "SHORT";
                      return (
                        <g>
                          <rect
                            x={PAD_LEFT + plotW * 0.45}
                            y={yTop}
                            width={plotW * 0.55}
                            height={Math.max(10, yBot - yTop)}
                            fill={isShort ? "#f43f5e" : "#10b981"}
                            fillOpacity="0.11"
                            stroke={isShort ? "#fb7185" : "#34d399"}
                            strokeOpacity="0.45"
                            strokeWidth="1"
                          />
                          <text
                            x={PAD_LEFT + plotW * 0.47}
                            y={yTop + 10}
                            fill={isShort ? "#fda4af" : "#6ee7b7"}
                            fontSize="9"
                            fontWeight="600"
                            fontFamily="JetBrains Mono, ui-monospace, monospace"
                          >
                            {isShort ? "BEAR" : "BULL"} OB
                          </text>
                        </g>
                      );
                    })()}
                    {inRange(ov.fvg_low) && inRange(ov.fvg_high) && (() => {
                      const yTop = chart.yForPrice(ov.fvg_high);
                      const yBot = chart.yForPrice(ov.fvg_low);
                      const isShort = ov.fvg_direction === "SHORT";
                      return (
                        <g>
                          <rect
                            x={PAD_LEFT + plotW * 0.62}
                            y={yTop}
                            width={plotW * 0.38}
                            height={Math.max(8, yBot - yTop)}
                            fill={isShort ? "#e11d48" : "#14b8a6"}
                            fillOpacity="0.13"
                            stroke={isShort ? "#fda4af" : "#2dd4bf"}
                            strokeOpacity="0.5"
                            strokeDasharray="3 2"
                            strokeWidth="1"
                          />
                          <text
                            x={CANDLE_ZONE_RIGHT - 4}
                            y={yTop + 10}
                            textAnchor="end"
                            fill={isShort ? "#fda4af" : "#5eead4"}
                            fontSize="9"
                            fontFamily="JetBrains Mono, ui-monospace, monospace"
                          >
                            FVG
                          </text>
                        </g>
                      );
                    })()}
                  </g>
                )}

                {/* 5. VWAP & Bollinger Squeeze Band */}
                {showVwapBb && (
                  <g>
                    {inRange(ov.bb_upper) && inRange(ov.bb_lower) && (() => {
                      const yU = chart.yForPrice(ov.bb_upper);
                      const yL = chart.yForPrice(ov.bb_lower);
                      return (
                        <g>
                          <rect
                            x={PAD_LEFT}
                            y={yU}
                            width={plotW}
                            height={Math.max(10, yL - yU)}
                            fill={ov.bb_squeeze ? "#a855f7" : "#64748b"}
                            fillOpacity={ov.bb_squeeze ? "0.08" : "0.04"}
                            stroke={ov.bb_squeeze ? "#c084fc" : "#94a3b8"}
                            strokeOpacity="0.4"
                            strokeDasharray="2 3"
                            strokeWidth="1"
                          />
                          {ov.bb_squeeze && (
                            <text x={PAD_LEFT + 6} y={yU + 10} fill="#d8b4fe" fontSize="9" fontWeight="600" fontFamily="JetBrains Mono, ui-monospace, monospace">
                              BB SQUEEZE
                            </text>
                          )}
                        </g>
                      );
                    })()}
                    {inRange(ov.vwap) && (() => {
                      const y = chart.yForPrice(ov.vwap);
                      return (
                        <g>
                          <line x1={PAD_LEFT} y1={y} x2={CANDLE_ZONE_RIGHT} y2={y} stroke="#22d3ee" strokeOpacity="0.8" strokeWidth="1.5" />
                          <text x={PAD_LEFT + 6} y={y - 3} fill="#67e8f9" fontSize="9" fontWeight="600" fontFamily="JetBrains Mono, ui-monospace, monospace">
                            VWAP {ov.vwap.toFixed(1)}
                          </text>
                        </g>
                      );
                    })()}
                  </g>
                )}
              </g>
            );
          })()}

          {/* Volume Bars */}
          {chart.visible.map((c, i) => {
            const x = chart.xForIndex(i);
            const h = Math.max(4, (c.volume / chart.maxVol) * (SUB_H * 0.72));
            const bullish = c.close >= c.open;
            return (
              <rect
                key={`v-${c.id}`}
                x={x - chart.bodyW * 0.4}
                y={SUB_BOTTOM - h}
                width={chart.bodyW * 0.8}
                height={h}
                rx="1.5"
                fill={bullish ? "#10b981" : "#f43f5e"}
                fillOpacity="0.28"
              />
            );
          })}

          {/* Sentiment Polarity Oscillator Wave */}
          <path
            d={chart.polarityPath}
            fill="none"
            stroke="#fb923c"
            strokeWidth="2.2"
            strokeLinecap="round"
            filter="url(#glowSoft)"
            opacity="0.9"
          />

          {/* Candlesticks */}
          {chart.visible.map((c, i) => {
            const x = chart.xForIndex(i);
            const bull = c.close >= c.open;
            const color = bull ? "#10b981" : "#f43f5e";
            const yHigh = chart.yForPrice(c.high);
            const yLow = chart.yForPrice(c.low);
            const yOpen = chart.yForPrice(c.open);
            const yClose = chart.yForPrice(c.close);
            const bodyTop = Math.min(yOpen, yClose);
            const bodyH = Math.max(2.5, Math.abs(yClose - yOpen));
            const isLast = i === chart.visible.length - 1;
            return (
              <g key={`c-${c.id}`}>
                <line
                  x1={x}
                  y1={yHigh}
                  x2={x}
                  y2={yLow}
                  stroke={color}
                  strokeWidth={isLast ? "2" : "1.5"}
                />
                <rect
                  x={x - chart.bodyW / 2}
                  y={bodyTop}
                  width={chart.bodyW}
                  height={bodyH}
                  rx="1.8"
                  fill={color}
                  fillOpacity={isLast ? 1 : 0.88}
                  filter={isLast ? "url(#glowSoft)" : undefined}
                />
              </g>
            );
          })}

          {/* Smooth EMA-9 Line */}
          <path
            d={chart.emaPath}
            fill="none"
            stroke="url(#emaGrad)"
            strokeWidth="2.5"
            strokeLinecap="round"
            filter="url(#glowSoft)"
          />

          {/* Active Setup / Order Dashed Levels & Animated Glowing Trajectories */}
          {levels.showProjections && (
            <g>
              {/* Horizontal level guides */}
              <line
                x1={chart.latestX}
                y1={tpY}
                x2={PLOT_RIGHT}
                y2={tpY}
                stroke="#10b981"
                strokeOpacity="0.55"
                strokeDasharray="4 4"
                strokeWidth="1.3"
              />
              <line
                x1={chart.latestX}
                y1={entryY}
                x2={PLOT_RIGHT}
                y2={entryY}
                stroke="#38bdf8"
                strokeOpacity="0.55"
                strokeDasharray="4 4"
                strokeWidth="1.3"
              />
              <line
                x1={chart.latestX}
                y1={slY}
                x2={PLOT_RIGHT}
                y2={slY}
                stroke="#f43f5e"
                strokeOpacity="0.6"
                strokeDasharray="4 4"
                strokeWidth="1.3"
              />

              {/* Animated flowing trajectory curves from latest candle */}
              <path
                d={`M${chart.latestX},${chart.latestY} Q${chart.latestX + 95},${chart.latestY - 12} ${PLOT_RIGHT - 18},${tpY}`}
                fill="none"
                stroke="#10b981"
                strokeWidth={highlightedId === "execution" ? "3" : "2.1"}
                className="dash-flow"
                filter="url(#glowSoft)"
              />
              <path
                d={`M${chart.latestX},${chart.latestY} L${PLOT_RIGHT - 12},${entryY}`}
                fill="none"
                stroke="#38bdf8"
                strokeWidth={highlightedId === "execution" ? "2.6" : "1.8"}
                className="dash-flow"
                opacity="0.85"
              />
              <path
                d={`M${chart.latestX},${chart.latestY} Q${chart.latestX + 65},${slY + 6} ${PLOT_RIGHT - 158},${slY}`}
                fill="none"
                stroke="#f43f5e"
                strokeWidth={highlightedId === "risk" ? "2.8" : "1.8"}
                className="dash-flow"
                filter="url(#glowSoft)"
                opacity="0.9"
              />

              {/* Right Axis Price Badges */}
              <g>
                <rect x={PLOT_RIGHT + 4} y={tpY - 9} width="66" height="18" rx="4" fill="#065f46" />
                <text x={PLOT_RIGHT + 37} y={tpY + 4} textAnchor="middle" fill="#a7f3d0" fontSize="10" fontWeight="700" fontFamily="JetBrains Mono, ui-monospace, monospace">
                  TP {levels.tp.toFixed(1)}
                </text>
              </g>
              <g>
                <rect x={PLOT_RIGHT + 4} y={entryY - 9} width="66" height="18" rx="4" fill="#075985" />
                <text x={PLOT_RIGHT + 37} y={entryY + 4} textAnchor="middle" fill="#bae6fd" fontSize="10" fontWeight="700" fontFamily="JetBrains Mono, ui-monospace, monospace">
                  {levels.entry.toFixed(2)}
                </text>
              </g>
              <g>
                <rect x={PLOT_RIGHT + 4} y={slY - 9} width="66" height="18" rx="4" fill="#881337" />
                <text x={PLOT_RIGHT + 37} y={slY + 4} textAnchor="middle" fill="#fecdd3" fontSize="10" fontWeight="700" fontFamily="JetBrains Mono, ui-monospace, monospace">
                  SL {levels.sl.toFixed(1)}
                </text>
              </g>
            </g>
          )}

          {/* Subtle Veto Halt Line across the projection zone */}
          {isVetoed && (
            <line
              x1={chart.latestX}
              y1={chart.latestY}
              x2={PLOT_RIGHT}
              y2={chart.latestY}
              stroke="#f43f5e"
              strokeWidth="2.4"
              className="dash-flow"
              filter="url(#glowSoft)"
            />
          )}

          {/* Interactive Tether Lines from each Avatar to its Feature Anchor */}
          {showAgents &&
            placedAvatars.map((p) => {
              const palette = AGENT_PALETTES[p.agent.id] ?? AGENT_PALETTES.market_scanner!;
              const { ring } = resolveEffectiveRing(p.agent.id, p.agent.status, vetoGate.status);
              const isActive = highlightedId === p.agent.id;
              return (
                <line
                  key={`tether-${p.agent.id}`}
                  x1={p.x}
                  y1={p.y}
                  x2={p.anchorX}
                  y2={p.anchorY}
                  stroke={isActive ? ring : palette.line}
                  strokeWidth={isActive ? "2.4" : "1.2"}
                  strokeOpacity={isActive ? "0.95" : highlightedId ? "0.18" : "0.45"}
                  className={isActive ? "dash-flow" : undefined}
                  strokeDasharray={isActive ? "6 4" : "3 4"}
                />
              );
            })}

          {/* Bottom Time Labels */}
          {chart.visible.map((c, i) => {
            const step = Math.max(4, Math.floor(chart.visible.length / 5));
            const isLast = i === chart.visible.length - 1;
            const tooCloseToLast = !isLast && chart.visible.length - 1 - i < Math.max(2, Math.ceil(step * 0.6));
            if (!isLast && (i % step !== 0 || tooCloseToLast)) {
              return null;
            }
            return (
              <text
                key={`t-${c.id}`}
                x={chart.xForIndex(i)}
                y={432}
                textAnchor="middle"
                fill="#475569"
                fontSize="10"
                fontFamily="JetBrains Mono, ui-monospace, monospace"
              >
                {c.timeLabel}
              </text>
            );
          })}
        </svg>

        {/* Expressive 6-Agent HTML/SVG Avatar Overlay (Razor-Sharp at Every Viewport) */}
        {showAgents && (
          <div className="pointer-events-none absolute inset-0 overflow-hidden">
            {placedAvatars.map((p) => {
              const leftPct = (p.x / VB_W) * 100;
              const topPct = (p.y / VB_H) * 100;
              const isSelected = selectedAgentId === p.agent.id;
              const isHovered = hoveredAgentId === p.agent.id;
              const isActive = isSelected || isHovered;
              const dimmed = highlightedId !== null && !isActive;
              const palette = AGENT_PALETTES[p.agent.id] ?? AGENT_PALETTES.market_scanner!;
              const { ring } = resolveEffectiveRing(p.agent.id, p.agent.status, vetoGate.status);

              const pillPosClass =
                p.pillSide === "above"
                  ? "bottom-full left-1/2 mb-1.5 -translate-x-1/2"
                  : p.pillSide === "below"
                  ? "top-full left-1/2 mt-1.5 -translate-x-1/2"
                  : p.pillSide === "right"
                  ? "left-full top-1/2 ml-2 -translate-y-1/2"
                  : "right-full top-1/2 mr-2 -translate-y-1/2";

              return (
                <button
                  key={p.agent.id}
                  type="button"
                  onClick={() => onSelectAgent(isSelected ? null : p.agent.id)}
                  onMouseEnter={() => setHoveredAgentId(p.agent.id)}
                  onMouseLeave={() => setHoveredAgentId(null)}
                  onFocus={() => setHoveredAgentId(p.agent.id)}
                  onBlur={() => setHoveredAgentId(null)}
                  aria-label={`${p.agent.name}: ${p.agent.status}. ${p.callout}`}
                  aria-pressed={isSelected}
                  className={`pointer-events-auto absolute -translate-x-1/2 -translate-y-1/2 rounded-full transition-[left,top,opacity,transform] duration-700 ease-out focus:outline-none focus-visible:ring-2 focus-visible:ring-emerald-400 ${
                    isActive ? "z-30 scale-110" : "z-20"
                  } ${dimmed ? "opacity-45" : "opacity-100"}`}
                  style={{ left: `${leftPct}%`, top: `${topPct}%` }}
                >
                  <AgentAvatar
                    agentId={p.agent.id}
                    status={p.agent.status}
                    vetoStatus={vetoGate.status}
                    size="md"
                    selected={isActive}
                    calmMode={calmMode}
                    className="scale-[0.72] sm:scale-[0.88] lg:scale-100"
                  />

                  {/* Floating Glassmorphism Speech Callout Pill (md+ desktop/tablet; mobile uses clean strip below) */}
                  <span
                    className={`pointer-events-none absolute hidden whitespace-nowrap rounded-lg border px-2 py-1 text-left backdrop-blur-md transition-opacity duration-200 md:block ${pillPosClass} ${
                      isActive
                        ? "bg-slate-900/95 shadow-lg"
                        : "bg-slate-900/88"
                    }`}
                    style={{
                      borderColor: isActive ? ring : "rgba(71,85,105,0.65)",
                    }}
                  >
                    <span className="flex items-center gap-1.5 text-[10px] leading-tight">
                      <span
                        className="font-bold tracking-wider"
                        style={{ color: p.agent.status === "VETOED" ? "#fda4af" : palette.accent }}
                      >
                        {palette.label}
                      </span>
                      <span className="tabular-mono font-medium text-slate-200">
                        {p.callout}
                      </span>
                    </span>
                  </span>
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Mobile Compact Focus Pill (prevents overlapping speech bubbles at 390px) */}
      {showAgents && focusedPlaced && (
        <div className="flex items-center justify-between gap-2 border-t border-slate-800/70 bg-slate-950/60 px-3.5 py-2 md:hidden">
          <div className="flex min-w-0 items-center gap-2">
            <AgentAvatar
              agentId={focusedPlaced.agent.id}
              status={focusedPlaced.agent.status}
              vetoStatus={vetoGate.status}
              size="sm"
              calmMode={calmMode}
            />
            <div className="min-w-0">
              <div className="truncate text-[11px] font-semibold text-slate-100">
                {focusedPlaced.agent.name}
              </div>
              <div className="truncate tabular-mono text-[10px] text-slate-400">
                {focusedPlaced.callout}
              </div>
            </div>
          </div>
          <span className="shrink-0 rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 tabular-mono text-[9px] font-bold uppercase tracking-wider text-slate-300">
            {focusedPlaced.agent.status}
          </span>
        </div>
      )}

      {/* Chart Animation Controls Bar (directly below the chart) */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800/80 bg-slate-950/85 px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setShowAgents((v) => !v)}
            aria-pressed={showAgents}
            className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-[11px] font-medium transition ${
              showAgents
                ? "border-emerald-500/45 bg-emerald-500/15 text-emerald-300"
                : "border-slate-700 bg-slate-900 text-slate-400 hover:text-slate-200"
            }`}
          >
            {showAgents ? (
              <Eye className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <EyeOff className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            <span>Show Agents</span>
          </button>

          <button
            type="button"
            onClick={toggleCalmMode}
            className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-[11px] font-medium transition ${
              !calmMode
                ? "border-sky-500/45 bg-sky-500/15 text-sky-300"
                : "border-slate-700 bg-slate-900 text-slate-300 hover:text-slate-100"
            }`}
          >
            {calmMode ? (
              <Play className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <Pause className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            <span>Animation: {calmMode ? "Calm" : "Normal"}</span>
          </button>

          <button
            type="button"
            onClick={() => setFollowAgents((v) => !v)}
            aria-pressed={followAgents}
            className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-[11px] font-medium transition ${
              followAgents
                ? "border-violet-500/45 bg-violet-500/15 text-violet-300"
                : "border-slate-700 bg-slate-900 text-slate-400 hover:text-slate-200"
            }`}
          >
            <Crosshair className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Follow Agents</span>
          </button>

          {/* Institutional Overlay Toggles */}
          {strategySuite?.overlays && (
            <div className="flex flex-wrap items-center gap-1.5 sm:ml-1 sm:border-l sm:border-slate-800 sm:pl-2">
              <button
                type="button"
                onClick={() => setShowAsianRange((v) => !v)}
                aria-pressed={showAsianRange}
                className={`rounded border px-2 py-0.5 tabular-mono text-[10px] font-semibold transition ${
                  showAsianRange
                    ? "border-sky-500/50 bg-sky-500/15 text-sky-300"
                    : "border-slate-700/80 bg-slate-900 text-slate-500 hover:text-slate-300"
                }`}
              >
                Asian Box
              </button>
              <button
                type="button"
                onClick={() => setShowInstLevels((v) => !v)}
                aria-pressed={showInstLevels}
                className={`rounded border px-2 py-0.5 tabular-mono text-[10px] font-semibold transition ${
                  showInstLevels
                    ? "border-amber-500/50 bg-amber-500/15 text-amber-300"
                    : "border-slate-700/80 bg-slate-900 text-slate-500 hover:text-slate-300"
                }`}
              >
                PDH/POC
              </button>
              <button
                type="button"
                onClick={() => setShowGoldenPocket((v) => !v)}
                aria-pressed={showGoldenPocket}
                className={`rounded border px-2 py-0.5 tabular-mono text-[10px] font-semibold transition ${
                  showGoldenPocket
                    ? "border-yellow-500/50 bg-yellow-500/15 text-yellow-200"
                    : "border-slate-700/80 bg-slate-900 text-slate-500 hover:text-slate-300"
                }`}
              >
                0.618 GP
              </button>
              <button
                type="button"
                onClick={() => setShowFvgOb((v) => !v)}
                aria-pressed={showFvgOb}
                className={`rounded border px-2 py-0.5 tabular-mono text-[10px] font-semibold transition ${
                  showFvgOb
                    ? "border-teal-500/50 bg-teal-500/15 text-teal-300"
                    : "border-slate-700/80 bg-slate-900 text-slate-500 hover:text-slate-300"
                }`}
              >
                FVG/OB
              </button>
              <button
                type="button"
                onClick={() => setShowVwapBb((v) => !v)}
                aria-pressed={showVwapBb}
                className={`rounded border px-2 py-0.5 tabular-mono text-[10px] font-semibold transition ${
                  showVwapBb
                    ? "border-purple-500/50 bg-purple-500/15 text-purple-300"
                    : "border-slate-700/80 bg-slate-900 text-slate-500 hover:text-slate-300"
                }`}
              >
                VWAP/BB
              </button>
            </div>
          )}
        </div>

        <div className="hidden lg:flex items-center gap-3 tabular-mono text-[10px] text-slate-500">
          <span className="inline-flex items-center gap-1">
            <span className="h-0.5 w-3 bg-teal-400" aria-hidden="true" /> EMA-9
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-0.5 w-3 border-t border-dashed border-violet-400" aria-hidden="true" /> BSL/SSL
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-0.5 w-3 border-t border-dashed border-emerald-400" aria-hidden="true" /> TP
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-0.5 w-3 border-t border-dashed border-sky-400" aria-hidden="true" /> Entry
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-0.5 w-3 border-t border-dashed border-rose-400" aria-hidden="true" /> ATR SL
          </span>
        </div>
      </div>
    </section>
  );
}
