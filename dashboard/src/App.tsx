import { useMemo, useState } from "react";
import { PlayCircle, ShieldAlert } from "lucide-react";
import { AgentChartStage } from "./components/AgentChartStage";
import { AgentGrid } from "./components/AgentGrid";
import { AuditLog } from "./components/AuditLog";
import { HeaderBar } from "./components/HeaderBar";
import { OrderFeed } from "./components/OrderFeed";
import { StrategyMatrix } from "./components/StrategyMatrix";
import { VetoGateBanner } from "./components/VetoGateBanner";
import { ZcashDeskPanel } from "./components/ZcashDeskPanel";
import { useTradingSocket } from "./hooks/useTradingSocket";

function getPreferredReducedMotion(): boolean {
  if (typeof window === "undefined" || !window.matchMedia) return false;
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

export function App() {
  const {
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
  } = useTradingSocket();

  const [selectedAgentId, setSelectedAgentId] = useState<string | null>(null);
  const [calmMode, setCalmMode] = useState<boolean>(getPreferredReducedMotion);

  const fullState = useMemo(
    () => ({
      symbol: "XAU/USD",
      connectionStatus,
      mockMode,
      marketTick,
      feedHealth,
      vetoGate,
      riskPlan,
      circuitBreaker,
      tradeMemory,
      zcashDeskSummary: zcashDesk
        ? {
            paperEquity: zcashDesk.paperEquity,
            activeLegCount: zcashDesk.activeLegCount,
            direction: zcashDesk.direction,
            stoppedForDay: zcashDesk.stoppedForDay,
            realizedPnl: zcashDesk.realizedPnl,
          }
        : null,
      strategySuiteSummary: strategySuite
        ? {
            timeframe: strategySuite.timeframe,
            active_regime: strategySuite.active_regime,
            dominant_direction: strategySuite.dominant_direction,
            confluence_score: strategySuite.confluence_score,
            agreeing_ab_count: strategySuite.agreeing_ab_count,
            signal_count: strategySuite.signals.length,
            adr_exhaustion_warning: strategySuite.adr_exhaustion_warning,
            anti_overload_blocked: strategySuite.anti_overload_blocked,
            sr_trap_penalized: strategySuite.sr_trap_penalized,
          }
        : null,
      agents,
      latestExecutionOrder:
        executionOrders.length > 0 ? executionOrders[executionOrders.length - 1] : null,
      executionOrderCount: executionOrders.length,
      auditEventCount: auditEvents.length + archivedAuditCount,
    }),
    [
      connectionStatus,
      mockMode,
      marketTick,
      feedHealth,
      vetoGate,
      riskPlan,
      circuitBreaker,
      tradeMemory,
      zcashDesk,
      strategySuite,
      agents,
      executionOrders,
      auditEvents.length,
      archivedAuditCount,
    ]
  );

  return (
    <div
      data-motion={calmMode ? "calm" : "normal"}
      className="min-h-screen bg-slate-950 text-slate-100"
    >
      <HeaderBar
        connectionStatus={connectionStatus}
        mockMode={mockMode}
        onToggleMockMode={setMockMode}
        onReconnect={reconnect}
        marketTick={marketTick}
        feedHealth={feedHealth}
        wsLatencyMs={wsLatencyMs}
        lastTickAgeMs={lastTickAgeMs}
        reconnectAttempt={reconnectAttempt}
      />

      <VetoGateBanner vetoGate={vetoGate} />

      <main className="mx-auto max-w-[1600px] space-y-6 px-4 py-6 sm:px-6">
        {/* Live Scenario Triggers (only active against live FastAPI backend) */}
        {!mockMode && connectionStatus === "OPEN" && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-900/50 px-3.5 py-2">
            <span className="text-[11px] font-medium text-slate-400">
              Backend Paper-Trading Harness Triggers:
            </span>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => triggerScenario("happy_path_bullish")}
                className="inline-flex items-center gap-1 rounded border border-emerald-500/40 bg-emerald-500/10 px-2.5 py-1 text-[11px] font-medium text-emerald-300 hover:bg-emerald-500/20"
              >
                <PlayCircle className="h-3 w-3" aria-hidden="true" />
                Run Bullish Setup
              </button>
              <button
                type="button"
                onClick={() => triggerScenario("veto_news_blackout")}
                className="inline-flex items-center gap-1 rounded border border-rose-500/40 bg-rose-500/10 px-2.5 py-1 text-[11px] font-medium text-rose-300 hover:bg-rose-500/20"
              >
                <ShieldAlert className="h-3 w-3" aria-hidden="true" />
                Trigger News Veto
              </button>
              <button
                type="button"
                onClick={() => triggerScenario("veto_spread_spike")}
                className="inline-flex items-center gap-1 rounded border border-rose-500/40 bg-rose-500/10 px-2.5 py-1 text-[11px] font-medium text-rose-300 hover:bg-rose-500/20"
              >
                <ShieldAlert className="h-3 w-3" aria-hidden="true" />
                Trigger Spread Veto
              </button>
            </div>
          </div>
        )}

        <AgentChartStage
          agents={agents}
          vetoGate={vetoGate}
          marketTick={marketTick}
          executionOrders={executionOrders}
          riskPlan={riskPlan}
          strategySuite={strategySuite}
          selectedAgentId={selectedAgentId}
          onSelectAgent={setSelectedAgentId}
          mockMode={mockMode}
          calmMode={calmMode}
          onToggleCalmMode={() => setCalmMode((v) => !v)}
        />

        <AgentGrid
          agents={agents}
          flashedAgentIds={flashedAgentIds}
          vetoStatus={vetoGate.status}
          selectedAgentId={selectedAgentId}
          onSelectAgent={setSelectedAgentId}
          calmMode={calmMode}
        />

        <StrategyMatrix strategySuite={strategySuite} />

        <ZcashDeskPanel
          desk={zcashDesk}
          onTestRun={triggerZcashRun}
          onReset={resetZcashDesk}
        />

        <OrderFeed orders={executionOrders} />

        <AuditLog
          events={auditEvents}
          archivedCount={archivedAuditCount}
          fullState={fullState}
        />

        <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-900 pt-3 tabular-mono text-[11px] text-slate-600">
          <span>
            Endpoint: {mockMode ? "local://mock-simulator" : wsUrl}
          </span>
          <span>
            Feed: {feedHealth?.provider ?? "—"} · Paper Trading Safety Enabled
          </span>
        </footer>
      </main>
    </div>
  );
}

export default App;
