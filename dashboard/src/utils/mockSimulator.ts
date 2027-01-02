import type {
  AgentState,
  AuditEvent,
  MarketTick,
  TradingWsMessage,
  VetoGateState,
} from "../types/trading";
import { buildMockStrategySuite } from "./mockStrategySuite";
import { createMockZcashDesk } from "./mockZcashDesk";

export interface MockSimulatorHandle {
  stop: () => void;
  triggerZcashRun: (reset?: boolean) => void;
  resetZcashDesk: () => void;
}

const INITIAL_AGENTS: AgentState[] = [
  {
    id: "market_scanner",
    name: "Market Scanner",
    role: "Market Data",
    status: "APPROVED",
    confidence: 0.94,
    lastMessage: "London/NY Overlap · vol=normal · spread=1.9p · freshness=11s",
    latencyMs: 18,
    updatedAt: new Date().toISOString(),
  },
  {
    id: "liquidity",
    name: "Liquidity Agent",
    role: "Signal Engine",
    status: "SIGNAL_LONG",
    confidence: 0.78,
    lastMessage: "Asian Low swept w/ rejection · BSL pool @ 2692.50 · H1 Bullish OB",
    latencyMs: 44,
    updatedAt: new Date().toISOString(),
  },
  {
    id: "technical",
    name: "Technical Agent",
    role: "Compliance",
    status: "SIGNAL_LONG",
    confidence: 0.84,
    lastMessage: "D1/H4/H1 bullish EMA stack · M15 BOS_BULL · BUY @ 2684.40 (R:R 1:2.7)",
    latencyMs: 52,
    updatedAt: new Date().toISOString(),
  },
  {
    id: "sentiment",
    name: "Sentiment Agent",
    role: "Macro/News",
    status: "SIGNAL_LONG",
    confidence: 0.76,
    lastMessage: "DXY -0.42% · US10Y real yield -5.5 bps · safe-haven flow supportive",
    latencyMs: 61,
    updatedAt: new Date().toISOString(),
  },
  {
    id: "risk",
    name: "Risk Management",
    role: "Risk Manager",
    status: "APPROVED",
    confidence: 0.98,
    lastMessage: "1.25 lots · Risk 0.99% ($992) · ATR SL buf $2.10 · DD rem 2.75%",
    latencyMs: 12,
    updatedAt: new Date().toISOString(),
  },
  {
    id: "execution",
    name: "Execution Agent",
    role: "Execution",
    status: "APPROVED",
    confidence: 1.0,
    lastMessage: "FILLED [DRY-RUN/paper] BUY 1.25 lots @ 2684.43 (SL 2676.42 / TP 2706.24)",
    latencyMs: 29,
    updatedAt: new Date().toISOString(),
  },
];

/**
 * Lightweight client-side simulator emitting realistic XAU/USD ticks,
 * agent cycles, VETO triggers, COOLDOWN recovery, ExecutionOrders, and append-only audit logs.
 */
export function startMockTradingStream(
  onMessage: (msg: TradingWsMessage) => void
): MockSimulatorHandle {
  let seq = 1;
  let mid = 2684.4;
  let cycle = 0;
  let zecPrice = 50.0;
  const zecDesk = createMockZcashDesk(80.0);

  const makeAudit = (
    source: string,
    severity: AuditEvent["severity"],
    eventType: string,
    summary: string,
    payload?: Record<string, unknown>
  ): AuditEvent => ({
    id: `mock-${Date.now()}-${seq}`,
    seq: seq++,
    timestamp: new Date().toISOString(),
    source,
    severity,
    eventType,
    summary,
    payload,
  });

  // Emit immediate snapshot on start
  const initialTick: MarketTick = {
    symbol: "XAU/USD",
    bid: 2684.3,
    ask: 2684.49,
    spread: 1.9,
    timestamp: new Date().toISOString(),
    source: "MOCK",
  };
  const initialSuite = buildMockStrategySuite(mid, {
    regime: "session",
    bias: "LONG",
    adrWarning: false,
    srTrap: false,
    antiOverload: false,
    bbSqueeze: true,
  });
  onMessage({
    type: "snapshot",
    timestamp: new Date().toISOString(),
    agents: INITIAL_AGENTS.map((a) => ({ ...a, updatedAt: new Date().toISOString() })),
    vetoGate: {
      active: true,
      status: "OPEN",
      triggeredRules: [],
      reasons: [],
      updatedAt: new Date().toISOString(),
    },
    executionOrders: [
      {
        id: "xau-mock01a2b3c4d5e6",
        action: "BUY",
        orderType: "MARKET",
        symbol: "XAU/USD",
        entry: 2684.43,
        stopLoss: 2676.42,
        takeProfit: 2706.24,
        atrBufferUsd: 2.1,
        lotSize: 1.25,
        rrRatio: 2.72,
        riskPct: 0.99,
        idempotencyKey: "xau-mock01a2b3c4d5e6",
        mode: "dry-run",
        brokerProvider: "paper",
        brokerOrderId: "PAPER-MOCK1049",
        brokerStatus: "FILLED",
        slippagePips: 0.3,
        executedAtUtc: new Date().toISOString(),
        summary: "FILLED [DRY-RUN/paper] BUY 1.25 lots XAU/USD @ 2684.43 (SL=2676.42, TP=2706.24)",
      },
    ],
    riskPlan: {
      approved: true,
      lot_size: 1.25,
      risk_pct: 0.99,
      rr_ratio: 2.72,
      atr_buffer_usd: 2.1,
      daily_drawdown_remaining_pct: 2.75,
    },
    auditEvents: [
      makeAudit("system", "INFO", "STREAM_CONNECTED", "Mock XAU/USD simulator active (no backend required).", {
        mode: "dry-run",
        symbol: "XAU/USD",
      }),
      makeAudit(
        "veto_gate_node",
        "INFO",
        "VETO_PASSED",
        "Pre-risk Veto Gate PASSED (risk_score=0.22). Routing to risk_node.",
        { risk_score: 0.22, spread_pips: 1.9, blackout_active: false }
      ),
      makeAudit(
        "execution_node",
        "INFO",
        "ORDER_FILLED",
        "FILLED [DRY-RUN/paper] BUY 1.25 lots XAU/USD @ 2684.43 (SL=2676.42, TP=2706.24).",
        { broker_order_id: "PAPER-MOCK1049", lot_size: 1.25, rr_ratio: 2.72, atr_buffer_usd: 2.1 }
      ),
    ],
    marketTick: initialTick,
    feedHealth: {
      provider: "MOCK",
      connected: true,
      last_tick_utc: initialTick.timestamp,
      stale_ticks_dropped: 0,
      reconnect_count: 0,
    },
    strategySuite: initialSuite,
    strategySignals: initialSuite.signals,
    zcashDesk: zecDesk.status(),
  });

  // High-frequency XAU/USD tick emitter (every 700ms with smooth sinusoidal swing waves)
  let tickStep = 0;
  const tickTimer = window.setInterval(() => {
    tickStep += 1;
    const wave = Math.sin(tickStep * 0.35) * 0.52;
    const jitter = (Math.random() - 0.5) * 0.48;
    mid = Math.max(2660, Math.min(2712, mid + wave + jitter));
    const spreadPips = Number((1.6 + Math.random() * 0.9).toFixed(1));
    const spreadUsd = spreadPips * 0.1;
    const bid = Number((mid - spreadUsd / 2).toFixed(2));
    const ask = Number((mid + spreadUsd / 2).toFixed(2));

    onMessage({
      type: "market_tick",
      tick: {
        symbol: "XAU/USD",
        bid,
        ask,
        spread: spreadPips,
        timestamp: new Date().toISOString(),
        source: "MOCK",
      },
    });
  }, 700);

  // Agent & Veto Gate scenario cycle (every 4.2s)
  const scenarioTimer = window.setInterval(() => {
    cycle += 1;
    const now = new Date().toISOString();
    const step = cycle % 6;

    if (step === 1) {
      const suite = buildMockStrategySuite(mid, { regime: "session", bias: "LONG", bbSqueeze: true });
      onMessage({ type: "strategy_update", strategySuite: suite, strategySignals: suite.signals });
      onMessage({
        type: "agent_update",
        agent: {
          ...INITIAL_AGENTS[0]!,
          status: "ANALYZING",
          lastMessage: "Scanning H1/M15 ATR-14 regime and USD macro calendar (+/-30m)...",
          latencyMs: 21,
          updatedAt: now,
        },
      });
      onMessage({
        type: "agent_update",
        agent: {
          ...INITIAL_AGENTS[1]!,
          status: "SIGNAL_LONG",
          confidence: 0.82,
          lastMessage: `BSL ${(mid + 5.8).toFixed(2)} pool intact · SSL sweep confirmed`,
          latencyMs: 39,
          updatedAt: now,
        },
      });
      onMessage({
        type: "audit_event",
        event: makeAudit("market_scanner_node", "INFO", "SCAN_STARTED", "Evaluating London/NY overlap liquidity."),
      });
    } else if (step === 2) {
      const suite = buildMockStrategySuite(mid, {
        regime: "ranging",
        bias: "SHORT",
        adrWarning: true,
        srTrap: true,
        bbSqueeze: false,
      });
      onMessage({ type: "strategy_update", strategySuite: suite, strategySignals: suite.signals });
      // Trigger a dramatic Veto Gate halt (Spread Spike / News Blackout)
      const veto: VetoGateState = {
        active: true,
        status: "VETOED",
        ruleId: "SPREAD_LIQUIDITY_VETO",
        triggeredRules: ["SPREAD_LIQUIDITY_VETO", "NEWS_BLACKOUT_VETO"],
        reasons: [
          "XAU/USD spread spike (6.40 pips > max 3.50 pips).",
          "High-impact US Core CPI print within +/-30 min blackout window.",
        ],
        reason: "XAU/USD spread spike (6.40 pips > max 3.50 pips); US Core CPI within +/-30m.",
        triggeredBy: "market_scanner_node",
        threshold: "<= 3.5 pips",
        observedValue: "6.4 pips",
        updatedAt: now,
      };
      onMessage({ type: "veto_update", vetoGate: veto });
      onMessage({
        type: "order_update",
        order: {
          id: `abort-mock-${cycle}`,
          action: "HOLD",
          orderType: "NONE",
          symbol: "XAU/USD",
          entry: null,
          stopLoss: null,
          takeProfit: null,
          atrBufferUsd: null,
          lotSize: 0,
          rrRatio: null,
          riskPct: null,
          idempotencyKey: `abort-mock-${cycle}`,
          mode: "dry-run",
          brokerProvider: "none",
          brokerOrderId: null,
          brokerStatus: "NO_TRADE",
          slippagePips: 0,
          executedAtUtc: now,
          summary: "ABORT -> NO_TRADE: SPREAD_LIQUIDITY_VETO, NEWS_BLACKOUT_VETO",
        },
      });
      onMessage({
        type: "agent_update",
        agent: {
          ...INITIAL_AGENTS[0]!,
          status: "VETOED",
          confidence: 0.99,
          lastMessage: "SPREAD spread=6.4p (spike) > max 3.5p · Execution halted.",
          latencyMs: 14,
          updatedAt: now,
        },
      });
      onMessage({
        type: "agent_update",
        agent: {
          ...INITIAL_AGENTS[4]!,
          status: "IDLE",
          confidence: undefined,
          lastMessage: "Skipped — halted at pre-risk Veto Gate.",
          latencyMs: 0,
          updatedAt: now,
        },
      });
      onMessage({
        type: "agent_update",
        agent: {
          ...INITIAL_AGENTS[5]!,
          status: "VETOED",
          lastMessage: "ABORT -> NO_TRADE (Pre-Risk Veto Gate triggered).",
          latencyMs: 4,
          updatedAt: now,
        },
      });
      onMessage({
        type: "audit_event",
        event: makeAudit(
          "veto_gate_node",
          "VETO",
          "VETO_TRIGGERED",
          "SPREAD_LIQUIDITY_VETO: observed 6.4 pips > max 3.5 pips. Order routing locked.",
          { triggeredRules: veto.triggeredRules, reasons: veto.reasons, risk_score: 0.89 }
        ),
      });
    } else if (step === 3) {
      // Enter amber COOLDOWN window (15s remaining)
      const cooldownUntil = new Date(Date.now() + 15_000).toISOString();
      onMessage({
        type: "veto_update",
        vetoGate: {
          active: true,
          status: "COOLDOWN",
          ruleId: "SPREAD_LIQUIDITY_VETO",
          reason: "Spread normalizing. Waiting for 15s stability window before re-arming execution.",
          triggeredBy: "veto_gate_node",
          threshold: "<= 3.5 pips for 15s",
          observedValue: "2.3 pips",
          cooldownUntil,
          updatedAt: now,
        },
      });
      onMessage({
        type: "audit_event",
        event: makeAudit(
          "veto_gate_node",
          "WARN",
          "COOLDOWN_ENTERED",
          "Spread normalized to 2.3 pips; cooldown timer armed until stability confirmed.",
          { cooldownUntil }
        ),
      });
    } else if (step === 4) {
      const suite = buildMockStrategySuite(mid, { regime: "ranging", bias: "NEUTRAL", antiOverload: true });
      onMessage({ type: "strategy_update", strategySuite: suite, strategySignals: suite.signals });
      // Re-open gate cleanly
      onMessage({
        type: "veto_update",
        vetoGate: {
          active: true,
          status: "OPEN",
          triggeredRules: [],
          reasons: [],
          updatedAt: now,
        },
      });
      onMessage({
        type: "agent_update",
        agent: {
          ...INITIAL_AGENTS[0]!,
          status: "APPROVED",
          confidence: 0.95,
          lastMessage: "Spread steady 1.8p · Volatility normal · No news blackout within 30m.",
          latencyMs: 16,
          updatedAt: now,
        },
      });
      onMessage({
        type: "audit_event",
        event: makeAudit("veto_gate_node", "INFO", "VETO_CLEARED", "Deterministic Veto Gate PASSED — Execution permitted."),
      });
    } else if (step === 5) {
      const suite = buildMockStrategySuite(mid, { regime: "breakout", bias: "SHORT", bbSqueeze: true });
      onMessage({ type: "strategy_update", strategySuite: suite, strategySignals: suite.signals });
      const price = mid.toFixed(2);
      onMessage({
        type: "agent_update",
        agent: {
          ...INITIAL_AGENTS[2]!,
          status: "SIGNAL_SHORT",
          confidence: 0.72,
          lastMessage: `M15 liquidity sweep rejected @ ${price} · Bearish CHoCH watching SL.`,
          latencyMs: 49,
          updatedAt: now,
        },
      });
      onMessage({
        type: "audit_event",
        event: makeAudit(
          "technical_node",
          "WARN",
          "CONFLUENCE_SHIFT",
          `M15 short-term CHoCH detected @ ${price}; monitoring sentiment alignment.`,
          { bias: "bearish", confidence: 0.72 }
        ),
      });
    } else {
      const suite = buildMockStrategySuite(mid, { regime: "trending", bias: "LONG", bbSqueeze: false });
      onMessage({ type: "strategy_update", strategySuite: suite, strategySignals: suite.signals });
      const fill = Number(mid.toFixed(2));
      const sl = Number((fill - 8.2).toFixed(2));
      const tp = Number((fill + 21.3).toFixed(2));
      const key = `xau-mock-${cycle.toString().padStart(4, "0")}`;
      onMessage({
        type: "order_update",
        order: {
          id: key,
          action: "BUY",
          orderType: "MARKET",
          symbol: "XAU/USD",
          entry: fill,
          stopLoss: sl,
          takeProfit: tp,
          atrBufferUsd: 2.1,
          lotSize: 1.1,
          rrRatio: 2.6,
          riskPct: 0.9,
          idempotencyKey: key,
          mode: "dry-run",
          brokerProvider: "paper",
          brokerOrderId: `PAPER-${cycle.toString().padStart(4, "0")}`,
          brokerStatus: "FILLED",
          slippagePips: 0.2,
          executedAtUtc: now,
          summary: `FILLED [DRY-RUN/paper] BUY 1.10 lots @ ${fill.toFixed(2)} (SL=${sl.toFixed(2)}, TP=${tp.toFixed(2)})`,
        },
      });
      onMessage({
        type: "agent_update",
        agent: {
          ...INITIAL_AGENTS[2]!,
          status: "SIGNAL_LONG",
          confidence: 0.85,
          lastMessage: `HTF bullish continuation confirmed @ ${fill.toFixed(2)} · R:R 1:2.6`,
          latencyMs: 46,
          updatedAt: now,
        },
      });
      onMessage({
        type: "agent_update",
        agent: {
          ...INITIAL_AGENTS[5]!,
          status: "APPROVED",
          confidence: 1.0,
          lastMessage: `FILLED [DRY-RUN/paper] BUY 1.10 lots @ ${fill.toFixed(2)}`,
          latencyMs: 25,
          updatedAt: now,
        },
      });
      onMessage({
        type: "audit_event",
        event: makeAudit(
          "execution_node",
          "INFO",
          "ORDER_FILLED",
          `FILLED [DRY-RUN/paper] BUY 1.10 lots XAU/USD @ ${fill.toFixed(2)}.`,
          { lot_size: 1.1, fill_price: fill, idempotency_key: key, atr_buffer_usd: 2.1 }
        ),
      });
    }
  }, 4500);

  // Isolated ZEC 75x paper desk mock tick emitter (every 2.1s when ?mock=1 is active)
  let zecStep = 0;
  const emitZecStep = (price: number) => {
    const res = zecDesk.processTick(Number(price.toFixed(4)));
    for (const fired of res.fired) {
      onMessage({
        type: "desk_member_fired",
        event: fired,
        zcashDesk: res.status,
      });
    }
    onMessage({
      type: "zcash_desk_update",
      zcashDesk: res.status,
    });
  };
  const zecTimer = window.setInterval(() => {
    zecStep += 1;
    const drift = zecStep % 14 < 9 ? 0.0011 : -0.0018;
    zecPrice = Math.max(25, zecPrice * (1 + drift));
    emitZecStep(zecPrice);
  }, 2100);

  const triggerZcashRun = (reset = false) => {
    if (reset) {
      zecDesk.reset(true);
      zecPrice = 50.0;
    }
    const base = zecDesk.status().pivotPrice ?? zecPrice;
    const runPrices = [
      base,
      base * 1.0017, // Leg 1 Analyst
      base * 1.0046, // Leg 2 Trader
      base * 1.0075, // Leg 3 Risk
      base * 1.0104, // Leg 4 Broker
      base * 1.0133, // Leg 5 Quant
      base * 1.0162, // Leg 6 Research
      base * 1.0191, // Leg 7 Assistant
      base * 1.0220, // Leg 8 Boss
      base * 1.0155, // Multi-leg trail stop (-0.64%) closes all legs -> Boss DONE FOR DAY
    ];
    for (const p of runPrices) {
      zecPrice = p;
      emitZecStep(p);
    }
  };

  const resetZcashDesk = () => {
    zecPrice = 50.0;
    onMessage({
      type: "zcash_desk_update",
      zcashDesk: zecDesk.reset(true),
    });
  };

  return {
    stop: () => {
      window.clearInterval(tickTimer);
      window.clearInterval(scenarioTimer);
      window.clearInterval(zecTimer);
    },
    triggerZcashRun,
    resetZcashDesk,
  };
}
