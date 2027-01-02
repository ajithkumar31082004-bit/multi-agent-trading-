export type AgentRole =
  | "Market Data"
  | "Signal Engine"
  | "Risk Manager"
  | "Macro/News"
  | "Execution"
  | "Compliance";

export type AgentStatus =
  | "IDLE"
  | "ANALYZING"
  | "SIGNAL_LONG"
  | "SIGNAL_SHORT"
  | "APPROVED"
  | "VETOED"
  | "ERROR"
  | "STALE";

export interface AgentState {
  id: string;
  name: string;
  role: AgentRole;
  status: AgentStatus;
  confidence?: number;
  lastMessage: string;
  latencyMs?: number;
  updatedAt: string;
}

export type VetoGateStatus = "OPEN" | "VETOED" | "COOLDOWN";

export interface VetoGateState {
  active: boolean;
  status: VetoGateStatus;
  ruleId?: string;
  triggeredRules?: string[];
  reasons?: string[];
  reason?: string;
  triggeredBy?: string;
  threshold?: string;
  observedValue?: string;
  cooldownUntil?: string;
  updatedAt: string;
}

export interface ExecutionOrderState {
  id: string;
  action: "BUY" | "SELL" | "HOLD";
  orderType: "MARKET" | "LIMIT" | "STOP" | "NONE";
  symbol: "XAU/USD";
  entry?: number | null;
  stopLoss?: number | null;
  takeProfit?: number | null;
  atrBufferUsd?: number | null;
  lotSize: number;
  rrRatio?: number | null;
  riskPct?: number | null;
  idempotencyKey: string;
  mode: "dry-run" | "live";
  brokerProvider: string;
  brokerOrderId?: string | null;
  brokerStatus: "FILLED" | "ACCEPTED" | "REJECTED" | "NO_TRADE" | "DUPLICATE_IGNORED";
  slippagePips: number;
  executedAtUtc: string;
  summary: string;
}

export type AuditSeverity = "INFO" | "WARN" | "CRITICAL" | "VETO";

export interface AuditEvent {
  id: string;
  seq: number;
  timestamp: string;
  source: string;
  severity: AuditSeverity;
  eventType: string;
  summary: string;
  payload?: Record<string, unknown>;
}

export interface MarketTick {
  symbol: "XAU/USD";
  bid: number;
  ask: number;
  spread: number;
  timestamp: string;
  source: "OANDA" | "MT5" | "MOCK";
}

export interface FeedHealth {
  provider: "OANDA" | "MT5" | "NONE" | "MOCK";
  connected: boolean;
  last_tick_utc?: string | null;
  last_error?: string | null;
  stale_ticks_dropped?: number;
  reconnect_count?: number;
}

export type ConnectionStatus =
  | "CONNECTING"
  | "OPEN"
  | "RECONNECTING"
  | "CLOSED"
  | "ERROR";

export type StrategyCategory =
  | "SMC"
  | "INSTITUTIONAL"
  | "LEVELS"
  | "PATTERNS"
  | "INDICATORS"
  | "ALT";

export type StrategyTier = "A" | "B" | "C" | "D" | "EXP";
export type StrategyDirection = "LONG" | "SHORT" | "NEUTRAL";
export type StrategyRegimeFit = "trending" | "ranging" | "breakout" | "session" | "macro";
export type MarketRegimeType = "trending" | "ranging" | "breakout" | "session";

export interface StrategySignalItem {
  name: string;
  category: StrategyCategory;
  tier: StrategyTier;
  regime_fit: StrategyRegimeFit;
  direction: StrategyDirection;
  confidence: number;
  key_levels: Record<string, number>;
  reason: string;
  enabled: boolean;
  weight: number;
}

export interface ChartOverlays {
  asian_high?: number | null;
  asian_low?: number | null;
  pdh?: number | null;
  pdl?: number | null;
  poc?: number | null;
  weekly_open?: number | null;
  fib_382?: number | null;
  fib_500?: number | null;
  fib_618?: number | null;
  fib_650?: number | null;
  fvg_low?: number | null;
  fvg_high?: number | null;
  fvg_direction?: "LONG" | "SHORT" | null;
  ob_low?: number | null;
  ob_high?: number | null;
  ob_direction?: "LONG" | "SHORT" | null;
  vwap?: number | null;
  bb_upper?: number | null;
  bb_lower?: number | null;
  bb_squeeze?: boolean;
}

export interface StrategySuiteState {
  timestamp_utc: string;
  timeframe: string;
  active_regime: MarketRegimeType;
  dominant_direction: StrategyDirection;
  confluence_score: number;
  weighted_confidence: number;
  agreeing_ab_count: number;
  anti_overload_blocked: boolean;
  adr_exhaustion_warning: boolean;
  sr_trap_penalized: boolean;
  entry_trigger_confirmed: boolean;
  entry_trigger_sources: string[];
  structural_sl_anchor?: number | null;
  signals: StrategySignalItem[];
  overlays: ChartOverlays;
  agent_buckets?: Record<string, string[]>;
  summary?: string;
}

export type ZcashStaffStatus = "IDLE" | "ACTIVE" | "FIRED" | "DONE FOR DAY";

export interface ZcashLegState {
  leg_index: number;
  role: string;
  direction: "LONG" | "SHORT";
  trigger_price: number;
  entry_fill: number;
  margin_usd: number;
  notional_usd: number;
  qty: number;
  entry_fee_usd: number;
  opened_at_utc: string;
}

export interface ZcashStaffMember {
  legIndex: number;
  role: string;
  status: ZcashStaffStatus;
  lastPnl: number | null;
  activeLeg: ZcashLegState | null;
}

export interface ZcashFiredEvent {
  type: "desk_member_fired";
  role: string;
  legIndex: number;
  direction: "LONG" | "SHORT";
  entry: number;
  exit: number;
  realizedPnl: number;
  paperEquity: number;
  reason: string;
  message: string;
  timestamp: string;
}

export interface ZcashDeskState {
  symbol: string;
  paperOnly: boolean;
  utcDay: string;
  startEquity: number;
  paperEquity: number;
  totalEquityWithUnrealized: number;
  unrealizedPnl: number;
  realizedPnl: number;
  totalFeesUsd: number;
  totalSlippageUsd: number;
  leverage: number;
  pivotPrice: number | null;
  lastPrice: number | null;
  bestPrice: number | null;
  direction: "LONG" | "SHORT" | null;
  activeLegCount: number;
  stopThresholdPct: number | null;
  stopPrice: number | null;
  trailDistancePct: number | null;
  nextPyramidPrice: number | null;
  stoppedForDay: boolean;
  feesEnabled: boolean;
  takerFeePct: number;
  slippageEnabled: boolean;
  slippagePct: number;
  staff: ZcashStaffMember[];
  openLegs: ZcashLegState[];
  recentFiredEvents: ZcashFiredEvent[];
  closedTradeCount: number;
}

export type TradingWsMessage =
  | {
      type: "snapshot";
      timestamp: string;
      agents: AgentState[];
      vetoGate: VetoGateState;
      auditEvents: AuditEvent[];
      executionOrders?: ExecutionOrderState[];
      riskPlan?: Record<string, unknown> | null;
      marketTick?: MarketTick | null;
      feedHealth?: FeedHealth | null;
      strategySuite?: StrategySuiteState | null;
      strategySignals?: StrategySignalItem[];
      zcashDesk?: ZcashDeskState | null;
      circuitBreaker?: Record<string, unknown> | null;
      tradeMemory?: Record<string, unknown> | null;
    }
  | {
      type: "strategy_update";
      strategySuite: StrategySuiteState;
      strategySignals?: StrategySignalItem[];
    }
  | {
      type: "zcash_desk_update";
      zcashDesk: ZcashDeskState;
    }
  | {
      type: "desk_member_fired";
      event: ZcashFiredEvent;
      zcashDesk: ZcashDeskState;
    }
  | {
      type: "agent_update";
      agent: AgentState;
    }
  | {
      type: "veto_update";
      vetoGate: VetoGateState;
    }
  | {
      type: "audit_event";
      event: AuditEvent;
    }
  | {
      type: "order_update";
      order: ExecutionOrderState;
      riskPlan?: Record<string, unknown> | null;
    }
  | {
      type: "market_tick";
      tick: MarketTick;
    }
  | {
      type: "pong";
      ts: string;
      clientTs?: number;
    };

// =============================================================================
// Runtime Schema Guards (Never crash on malformed WebSocket frames)
// =============================================================================

const AGENT_ROLES = new Set<string>([
  "Market Data",
  "Signal Engine",
  "Risk Manager",
  "Macro/News",
  "Execution",
  "Compliance",
]);

const AGENT_STATUSES = new Set<string>([
  "IDLE",
  "ANALYZING",
  "SIGNAL_LONG",
  "SIGNAL_SHORT",
  "APPROVED",
  "VETOED",
  "ERROR",
  "STALE",
]);

const VETO_STATUSES = new Set<string>(["OPEN", "VETOED", "COOLDOWN"]);
const SEVERITIES = new Set<string>(["INFO", "WARN", "CRITICAL", "VETO"]);
const TICK_SOURCES = new Set<string>(["OANDA", "MT5", "MOCK"]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function isAgentState(value: unknown): value is AgentState {
  if (!isRecord(value)) return false;
  return (
    typeof value.id === "string" &&
    typeof value.name === "string" &&
    typeof value.role === "string" &&
    AGENT_ROLES.has(value.role) &&
    typeof value.status === "string" &&
    AGENT_STATUSES.has(value.status) &&
    typeof value.lastMessage === "string" &&
    typeof value.updatedAt === "string" &&
    (value.confidence === undefined ||
      value.confidence === null ||
      (typeof value.confidence === "number" && Number.isFinite(value.confidence))) &&
    (value.latencyMs === undefined ||
      value.latencyMs === null ||
      (typeof value.latencyMs === "number" && Number.isFinite(value.latencyMs)))
  );
}

export function isVetoGateState(value: unknown): value is VetoGateState {
  if (!isRecord(value)) return false;
  return (
    typeof value.active === "boolean" &&
    typeof value.status === "string" &&
    VETO_STATUSES.has(value.status) &&
    typeof value.updatedAt === "string"
  );
}

export function isAuditEvent(value: unknown): value is AuditEvent {
  if (!isRecord(value)) return false;
  return (
    typeof value.id === "string" &&
    typeof value.seq === "number" &&
    Number.isFinite(value.seq) &&
    typeof value.timestamp === "string" &&
    typeof value.source === "string" &&
    typeof value.severity === "string" &&
    SEVERITIES.has(value.severity) &&
    typeof value.eventType === "string" &&
    typeof value.summary === "string"
  );
}

export function isMarketTick(value: unknown): value is MarketTick {
  if (!isRecord(value)) return false;
  return (
    value.symbol === "XAU/USD" &&
    typeof value.bid === "number" &&
    Number.isFinite(value.bid) &&
    typeof value.ask === "number" &&
    Number.isFinite(value.ask) &&
    typeof value.spread === "number" &&
    Number.isFinite(value.spread) &&
    typeof value.timestamp === "string" &&
    typeof value.source === "string" &&
    TICK_SOURCES.has(value.source)
  );
}

const ORDER_ACTIONS = new Set<string>(["BUY", "SELL", "HOLD"]);
const ORDER_TYPES = new Set<string>(["MARKET", "LIMIT", "STOP", "NONE"]);
const BROKER_STATUSES = new Set<string>([
  "FILLED",
  "ACCEPTED",
  "REJECTED",
  "NO_TRADE",
  "DUPLICATE_IGNORED",
]);

export function isExecutionOrderState(value: unknown): value is ExecutionOrderState {
  if (!isRecord(value)) return false;
  return (
    typeof value.id === "string" &&
    typeof value.action === "string" &&
    ORDER_ACTIONS.has(value.action) &&
    typeof value.orderType === "string" &&
    ORDER_TYPES.has(value.orderType) &&
    value.symbol === "XAU/USD" &&
    typeof value.lotSize === "number" &&
    Number.isFinite(value.lotSize) &&
    typeof value.idempotencyKey === "string" &&
    (value.mode === "dry-run" || value.mode === "live") &&
    typeof value.brokerProvider === "string" &&
    typeof value.brokerStatus === "string" &&
    BROKER_STATUSES.has(value.brokerStatus) &&
    typeof value.slippagePips === "number" &&
    typeof value.executedAtUtc === "string" &&
    typeof value.summary === "string"
  );
}

const STRATEGY_CATEGORIES = new Set<string>([
  "SMC",
  "INSTITUTIONAL",
  "LEVELS",
  "PATTERNS",
  "INDICATORS",
  "ALT",
]);
const STRATEGY_TIERS = new Set<string>(["A", "B", "C", "D", "EXP"]);
const STRATEGY_DIRECTIONS = new Set<string>(["LONG", "SHORT", "NEUTRAL"]);
const MARKET_REGIMES = new Set<string>(["trending", "ranging", "breakout", "session"]);

export function isStrategySignalItem(value: unknown): value is StrategySignalItem {
  if (!isRecord(value)) return false;
  return (
    typeof value.name === "string" &&
    typeof value.category === "string" &&
    STRATEGY_CATEGORIES.has(value.category) &&
    typeof value.tier === "string" &&
    STRATEGY_TIERS.has(value.tier) &&
    typeof value.regime_fit === "string" &&
    typeof value.direction === "string" &&
    STRATEGY_DIRECTIONS.has(value.direction) &&
    typeof value.confidence === "number" &&
    Number.isFinite(value.confidence) &&
    typeof value.reason === "string" &&
    typeof value.enabled === "boolean" &&
    typeof value.weight === "number" &&
    Number.isFinite(value.weight)
  );
}

export function isStrategySuiteState(value: unknown): value is StrategySuiteState {
  if (!isRecord(value)) return false;
  return (
    typeof value.timestamp_utc === "string" &&
    typeof value.timeframe === "string" &&
    typeof value.active_regime === "string" &&
    MARKET_REGIMES.has(value.active_regime) &&
    typeof value.dominant_direction === "string" &&
    STRATEGY_DIRECTIONS.has(value.dominant_direction) &&
    typeof value.confluence_score === "number" &&
    Array.isArray(value.signals) &&
    value.signals.every(isStrategySignalItem) &&
    isRecord(value.overlays)
  );
}

export function parseTradingWsMessage(raw: string): TradingWsMessage | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    console.warn("[useTradingSocket] Ignored non-JSON WebSocket frame.");
    return null;
  }

  if (!isRecord(parsed) || typeof parsed.type !== "string") {
    console.warn("[useTradingSocket] Ignored WebSocket frame missing `type`:", parsed);
    return null;
  }

  switch (parsed.type) {
    case "snapshot": {
      if (
        typeof parsed.timestamp !== "string" ||
        !Array.isArray(parsed.agents) ||
        !parsed.agents.every(isAgentState) ||
        !isVetoGateState(parsed.vetoGate) ||
        !Array.isArray(parsed.auditEvents) ||
        !parsed.auditEvents.every(isAuditEvent)
      ) {
        console.warn("[useTradingSocket] Ignored malformed snapshot frame.");
        return null;
      }
      const orders = Array.isArray(parsed.executionOrders)
        ? parsed.executionOrders.filter(isExecutionOrderState)
        : [];
      const suite = isStrategySuiteState(parsed.strategySuite)
        ? parsed.strategySuite
        : null;
      const signals = Array.isArray(parsed.strategySignals)
        ? parsed.strategySignals.filter(isStrategySignalItem)
        : undefined;
      return {
        type: "snapshot",
        timestamp: parsed.timestamp,
        agents: parsed.agents,
        vetoGate: parsed.vetoGate,
        auditEvents: parsed.auditEvents,
        executionOrders: orders,
        riskPlan: isRecord(parsed.riskPlan) ? parsed.riskPlan : null,
        marketTick: isMarketTick(parsed.marketTick) ? parsed.marketTick : null,
        feedHealth: isRecord(parsed.feedHealth) ? (parsed.feedHealth as unknown as FeedHealth) : null,
        strategySuite: suite,
        strategySignals: signals,
        zcashDesk: isRecord(parsed.zcashDesk) && Array.isArray(parsed.zcashDesk.staff)
          ? (parsed.zcashDesk as unknown as ZcashDeskState)
          : null,
        circuitBreaker: isRecord(parsed.circuitBreaker) ? parsed.circuitBreaker : null,
        tradeMemory: isRecord(parsed.tradeMemory) ? parsed.tradeMemory : null,
      };
    }
    case "strategy_update":
      if (!isStrategySuiteState(parsed.strategySuite)) {
        console.warn("[useTradingSocket] Ignored malformed strategy_update frame.");
        return null;
      }
      return {
        type: "strategy_update",
        strategySuite: parsed.strategySuite,
        strategySignals: Array.isArray(parsed.strategySignals)
          ? parsed.strategySignals.filter(isStrategySignalItem)
          : undefined,
      };
    case "zcash_desk_update":
      if (!isRecord(parsed.zcashDesk) || !Array.isArray(parsed.zcashDesk.staff)) {
        console.warn("[useTradingSocket] Ignored malformed zcash_desk_update frame.");
        return null;
      }
      return {
        type: "zcash_desk_update",
        zcashDesk: parsed.zcashDesk as unknown as ZcashDeskState,
      };
    case "desk_member_fired":
      if (
        !isRecord(parsed.event) ||
        !isRecord(parsed.zcashDesk) ||
        !Array.isArray(parsed.zcashDesk.staff)
      ) {
        console.warn("[useTradingSocket] Ignored malformed desk_member_fired frame.");
        return null;
      }
      return {
        type: "desk_member_fired",
        event: parsed.event as unknown as ZcashFiredEvent,
        zcashDesk: parsed.zcashDesk as unknown as ZcashDeskState,
      };
    case "agent_update":
      if (!isAgentState(parsed.agent)) {
        console.warn("[useTradingSocket] Ignored malformed agent_update frame.");
        return null;
      }
      return { type: "agent_update", agent: parsed.agent };
    case "veto_update":
      if (!isVetoGateState(parsed.vetoGate)) {
        console.warn("[useTradingSocket] Ignored malformed veto_update frame.");
        return null;
      }
      return { type: "veto_update", vetoGate: parsed.vetoGate };
    case "audit_event":
      if (!isAuditEvent(parsed.event)) {
        console.warn("[useTradingSocket] Ignored malformed audit_event frame.");
        return null;
      }
      return { type: "audit_event", event: parsed.event };
    case "order_update":
      if (!isExecutionOrderState(parsed.order)) {
        console.warn("[useTradingSocket] Ignored malformed order_update frame.");
        return null;
      }
      return {
        type: "order_update",
        order: parsed.order,
        riskPlan: isRecord(parsed.riskPlan) ? parsed.riskPlan : null,
      };
    case "market_tick":
      if (!isMarketTick(parsed.tick)) {
        console.warn("[useTradingSocket] Ignored malformed market_tick frame.");
        return null;
      }
      return { type: "market_tick", tick: parsed.tick };
    case "pong":
      if (typeof parsed.ts !== "string") {
        return null;
      }
      return {
        type: "pong",
        ts: parsed.ts,
        clientTs: typeof parsed.clientTs === "number" ? parsed.clientTs : undefined,
      };
    default:
      // Ignore direct graph run events or unknown message types safely
      return null;
  }
}

export const DEFAULT_AGENTS: AgentState[] = [
  {
    id: "market_scanner",
    name: "Market Scanner",
    role: "Market Data",
    status: "IDLE",
    lastMessage: "Waiting for XAU/USD feed tick...",
    latencyMs: 0,
    updatedAt: new Date(0).toISOString(),
  },
  {
    id: "liquidity",
    name: "Liquidity Agent",
    role: "Signal Engine",
    status: "IDLE",
    lastMessage: "Waiting for BSL/SSL liquidity map...",
    latencyMs: 0,
    updatedAt: new Date(0).toISOString(),
  },
  {
    id: "technical",
    name: "Technical Agent",
    role: "Compliance",
    status: "IDLE",
    lastMessage: "Waiting for D1/H4/H1/M15 confluence...",
    latencyMs: 0,
    updatedAt: new Date(0).toISOString(),
  },
  {
    id: "sentiment",
    name: "Sentiment Agent",
    role: "Macro/News",
    status: "IDLE",
    lastMessage: "Waiting for DXY & US10Y yield scan...",
    latencyMs: 0,
    updatedAt: new Date(0).toISOString(),
  },
  {
    id: "risk",
    name: "Risk Management",
    role: "Risk Manager",
    status: "IDLE",
    lastMessage: "1.0% risk cap · 1:2 R:R · 3.0% DD guard armed.",
    latencyMs: 0,
    updatedAt: new Date(0).toISOString(),
  },
  {
    id: "execution",
    name: "Execution Agent",
    role: "Execution",
    status: "IDLE",
    lastMessage: "Paper routing armed (idempotent brackets).",
    latencyMs: 0,
    updatedAt: new Date(0).toISOString(),
  },
];
