import { useCallback, useEffect, useRef, useState } from "react";
import {
  DEFAULT_AGENTS,
  parseTradingWsMessage,
  type AgentState,
  type AuditEvent,
  type ConnectionStatus,
  type ExecutionOrderState,
  type FeedHealth,
  type MarketTick,
  type StrategySuiteState,
  type TradingWsMessage,
  type VetoGateState,
  type ZcashDeskState,
} from "../types/trading";
import { startMockTradingStream, type MockSimulatorHandle } from "../utils/mockSimulator";

const DEFAULT_WS_URL = "ws://127.0.0.1:8000/ws/trading";
const MAX_DOM_AUDIT_EVENTS = 1000;
const MAX_ORDERS = 200;
const MAX_BACKOFF_MS = 30_000;
const HEARTBEAT_INTERVAL_MS = 10_000;

export interface UseTradingSocketResult {
  wsUrl: string;
  connectionStatus: ConnectionStatus;
  mockMode: boolean;
  setMockMode: (enabled: boolean) => void;
  agents: AgentState[];
  flashedAgentIds: Record<string, number>;
  vetoGate: VetoGateState;
  auditEvents: AuditEvent[];
  archivedAuditCount: number;
  executionOrders: ExecutionOrderState[];
  riskPlan: Record<string, unknown> | null;
  marketTick: MarketTick | null;
  feedHealth: FeedHealth | null;
  strategySuite: StrategySuiteState | null;
  zcashDesk: ZcashDeskState | null;
  circuitBreaker: Record<string, unknown> | null;
  tradeMemory: Record<string, unknown> | null;
  wsLatencyMs: number | null;
  lastTickAgeMs: number | null;
  reconnectAttempt: number;
  reconnect: () => void;
  triggerScenario: (scenario: string) => void;
  triggerZcashRun: (reset?: boolean) => void;
  resetZcashDesk: () => void;
}

function getInitialMockMode(): boolean {
  if (typeof window === "undefined") return false;
  const params = new URLSearchParams(window.location.search);
  return params.get("mock") === "1" || params.get("mock") === "true";
}

function sortAndDedupeAudit(events: AuditEvent[]): AuditEvent[] {
  const map = new Map<string, AuditEvent>();
  for (const ev of events) {
    map.set(ev.id, ev);
  }
  return Array.from(map.values()).sort((a, b) => {
    if (a.seq !== b.seq) return a.seq - b.seq;
    return a.timestamp.localeCompare(b.timestamp);
  });
}

export function useTradingSocket(): UseTradingSocketResult {
  const wsUrl = import.meta.env.VITE_TRADING_WS_URL?.trim() || DEFAULT_WS_URL;

  const [mockMode, setMockModeState] = useState<boolean>(getInitialMockMode);
  const [connectionStatus, setConnectionStatus] = useState<ConnectionStatus>("CONNECTING");
  const [agents, setAgents] = useState<AgentState[]>(DEFAULT_AGENTS);
  const [flashedAgentIds, setFlashedAgentIds] = useState<Record<string, number>>({});
  const [vetoGate, setVetoGate] = useState<VetoGateState>({
    active: true,
    status: "OPEN",
    triggeredRules: [],
    reasons: [],
    updatedAt: new Date().toISOString(),
  });
  const [auditEvents, setAuditEvents] = useState<AuditEvent[]>([]);
  const [archivedAuditCount, setArchivedAuditCount] = useState<number>(0);
  const [executionOrders, setExecutionOrders] = useState<ExecutionOrderState[]>([]);
  const [riskPlan, setRiskPlan] = useState<Record<string, unknown> | null>(null);
  const [marketTick, setMarketTick] = useState<MarketTick | null>(null);
  const [feedHealth, setFeedHealth] = useState<FeedHealth | null>(null);
  const [strategySuite, setStrategySuite] = useState<StrategySuiteState | null>(null);
  const [zcashDesk, setZcashDesk] = useState<ZcashDeskState | null>(null);
  const [circuitBreaker, setCircuitBreaker] = useState<Record<string, unknown> | null>(null);
  const [tradeMemory, setTradeMemory] = useState<Record<string, unknown> | null>(null);
  const [wsLatencyMs, setWsLatencyMs] = useState<number | null>(null);
  const [lastTickAgeMs, setLastTickAgeMs] = useState<number | null>(null);
  const [reconnectAttempt, setReconnectAttempt] = useState<number>(0);
  const [manualTrigger, setManualTrigger] = useState<number>(0);

  const socketRef = useRef<WebSocket | null>(null);
  const mockSimRef = useRef<MockSimulatorHandle | null>(null);
  const reconnectTimerRef = useRef<number | null>(null);
  const heartbeatTimerRef = useRef<number | null>(null);
  const attemptRef = useRef<number>(0);
  const lastTickReceivedRef = useRef<number | null>(null);
  const totalArchivedRef = useRef<number>(0);

  const clearTimers = useCallback(() => {
    if (reconnectTimerRef.current !== null) {
      window.clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = null;
    }
    if (heartbeatTimerRef.current !== null) {
      window.clearInterval(heartbeatTimerRef.current);
      heartbeatTimerRef.current = null;
    }
  }, []);

  const flashAgent = useCallback((id: string) => {
    const stamp = Date.now();
    setFlashedAgentIds((prev) => ({ ...prev, [id]: stamp }));
  }, []);

  const appendAuditEvents = useCallback((incoming: AuditEvent[]) => {
    if (incoming.length === 0) return;
    setAuditEvents((prev) => {
      const merged = sortAndDedupeAudit([...prev, ...incoming]);
      if (merged.length > MAX_DOM_AUDIT_EVENTS) {
        const overflow = merged.length - MAX_DOM_AUDIT_EVENTS;
        totalArchivedRef.current += overflow;
        setArchivedAuditCount(totalArchivedRef.current);
        return merged.slice(overflow);
      }
      return merged;
    });
  }, []);

  const handleMessage = useCallback(
    (msg: TradingWsMessage) => {
      switch (msg.type) {
        case "snapshot":
          setAgents(msg.agents);
          setVetoGate(msg.vetoGate);
          totalArchivedRef.current = 0;
          setArchivedAuditCount(0);
          setAuditEvents(sortAndDedupeAudit(msg.auditEvents).slice(-MAX_DOM_AUDIT_EVENTS));
          if (msg.executionOrders) {
            setExecutionOrders(msg.executionOrders.slice(-MAX_ORDERS));
          }
          if (msg.riskPlan !== undefined) {
            setRiskPlan(msg.riskPlan);
          }
          if (msg.marketTick) {
            setMarketTick(msg.marketTick);
            lastTickReceivedRef.current = Date.now();
          } else {
            setMarketTick(null);
            lastTickReceivedRef.current = null;
            setLastTickAgeMs(null);
          }
          setFeedHealth(msg.feedHealth ?? null);
          if (msg.strategySuite !== undefined) {
            setStrategySuite(msg.strategySuite ?? null);
          }
          if (msg.zcashDesk !== undefined) {
            setZcashDesk(msg.zcashDesk ?? null);
          }
          if (msg.circuitBreaker !== undefined) {
            setCircuitBreaker(msg.circuitBreaker ?? null);
          }
          if (msg.tradeMemory !== undefined) {
            setTradeMemory(msg.tradeMemory ?? null);
          }
          break;
        case "strategy_update":
          setStrategySuite(msg.strategySuite);
          break;
        case "zcash_desk_update":
          setZcashDesk(msg.zcashDesk);
          break;
        case "desk_member_fired":
          setZcashDesk(msg.zcashDesk);
          appendAuditEvents([
            {
              id: `zec-fired-${Date.now()}-${msg.event.legIndex}-${Math.random().toString(16).slice(2, 6)}`,
              seq: Date.now(),
              timestamp: msg.event.timestamp,
              source: "zcash_pyramid_desk",
              severity: "WARN",
              eventType: "DESK_MEMBER_FIRED",
              summary: msg.event.message,
              payload: msg.event as unknown as Record<string, unknown>,
            },
          ]);
          break;
        case "agent_update":
          setAgents((prev) => {
            const exists = prev.some((a) => a.id === msg.agent.id);
            if (!exists) return [...prev, msg.agent];
            return prev.map((a) => (a.id === msg.agent.id ? msg.agent : a));
          });
          flashAgent(msg.agent.id);
          break;
        case "veto_update":
          setVetoGate(msg.vetoGate);
          break;
        case "audit_event":
          appendAuditEvents([msg.event]);
          break;
        case "order_update":
          setExecutionOrders((prev) => [...prev, msg.order].slice(-MAX_ORDERS));
          if (msg.riskPlan !== undefined) {
            setRiskPlan(msg.riskPlan);
          }
          break;
        case "market_tick":
          setMarketTick(msg.tick);
          lastTickReceivedRef.current = Date.now();
          break;
        case "pong":
          if (typeof msg.clientTs === "number") {
            setWsLatencyMs(Math.max(0, Math.round(performance.now() - msg.clientTs)));
          }
          break;
      }
    },
    [appendAuditEvents, flashAgent]
  );

  // Track tick age continuously (every 250ms) for the HeaderBar telemetry
  useEffect(() => {
    const id = window.setInterval(() => {
      if (lastTickReceivedRef.current !== null) {
        setLastTickAgeMs(Math.max(0, Date.now() - lastTickReceivedRef.current));
      }
    }, 250);
    return () => window.clearInterval(id);
  }, []);

  // Main connection lifecycle (Real WebSocket OR Mock Stream)
  useEffect(() => {
    clearTimers();
    if (socketRef.current) {
      socketRef.current.close();
      socketRef.current = null;
    }

    if (mockMode) {
      setConnectionStatus("OPEN");
      setWsLatencyMs(6);
      setReconnectAttempt(0);
      attemptRef.current = 0;
      const sim = startMockTradingStream(handleMessage);
      mockSimRef.current = sim;
      return () => {
        sim.stop();
        mockSimRef.current = null;
      };
    }

    let cancelled = false;

    const connect = (isRetry: boolean) => {
      if (cancelled) return;
      setConnectionStatus(isRetry ? "RECONNECTING" : "CONNECTING");

      let ws: WebSocket;
      try {
        ws = new WebSocket(wsUrl);
      } catch (err) {
        console.warn("[useTradingSocket] WebSocket construction failed:", err);
        setConnectionStatus("ERROR");
        scheduleReconnect();
        return;
      }
      socketRef.current = ws;

      ws.onopen = () => {
        if (cancelled) {
          ws.close();
          return;
        }
        attemptRef.current = 0;
        setReconnectAttempt(0);
        setConnectionStatus("OPEN");
        ws.send(JSON.stringify({ type: "subscribe" }));

        heartbeatTimerRef.current = window.setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: "ping", ts: performance.now() }));
          }
        }, HEARTBEAT_INTERVAL_MS);
      };

      ws.onmessage = (event) => {
        if (typeof event.data !== "string") return;
        const parsed = parseTradingWsMessage(event.data);
        if (parsed !== null) {
          handleMessage(parsed);
        }
      };

      ws.onerror = () => {
        if (!cancelled) {
          setConnectionStatus("ERROR");
        }
      };

      ws.onclose = () => {
        if (heartbeatTimerRef.current !== null) {
          window.clearInterval(heartbeatTimerRef.current);
          heartbeatTimerRef.current = null;
        }
        if (cancelled) {
          setConnectionStatus("CLOSED");
          return;
        }
        scheduleReconnect();
      };
    };

    const scheduleReconnect = () => {
      if (cancelled) return;
      attemptRef.current += 1;
      setReconnectAttempt(attemptRef.current);
      const delay = Math.min(MAX_BACKOFF_MS, 1000 * 2 ** (attemptRef.current - 1));
      setConnectionStatus("RECONNECTING");
      reconnectTimerRef.current = window.setTimeout(() => {
        connect(true);
      }, delay);
    };

    connect(false);

    return () => {
      cancelled = true;
      clearTimers();
      if (socketRef.current) {
        socketRef.current.close();
        socketRef.current = null;
      }
    };
  }, [wsUrl, mockMode, manualTrigger, clearTimers, handleMessage]);

  const reconnect = useCallback(() => {
    attemptRef.current = 0;
    setReconnectAttempt(0);
    setManualTrigger((n) => n + 1);
  }, []);

  const setMockMode = useCallback((enabled: boolean) => {
    setMarketTick(null);
    lastTickReceivedRef.current = null;
    setLastTickAgeMs(null);
    setFeedHealth(null);
    setMockModeState(enabled);
  }, []);

  const triggerScenario = useCallback((scenario: string) => {
    const ws = socketRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: "run_scenario", scenario }));
    }
  }, []);

  const triggerZcashRun = useCallback((reset = false) => {
    if (mockSimRef.current) {
      mockSimRef.current.triggerZcashRun(reset);
      return;
    }
    const ws = socketRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: "simulate_zcash_run", reset, reset_equity: reset }));
    }
  }, []);

  const resetZcashDesk = useCallback(() => {
    if (mockSimRef.current) {
      mockSimRef.current.resetZcashDesk();
      return;
    }
    const ws = socketRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: "simulate_zcash_run", reset: true, reset_equity: true, prices: [50.0] }));
    }
  }, []);

  return {
    wsUrl,
    connectionStatus,
    mockMode,
    setMockMode,
    agents,
    flashedAgentIds,
    vetoGate,
    auditEvents,
    archivedAuditCount,
    executionOrders,
    riskPlan,
    marketTick,
    feedHealth,
    strategySuite,
    zcashDesk,
    circuitBreaker,
    tradeMemory,
    wsLatencyMs,
    lastTickAgeMs,
    reconnectAttempt,
    reconnect,
    triggerScenario,
    triggerZcashRun,
    resetZcashDesk,
  };
}
