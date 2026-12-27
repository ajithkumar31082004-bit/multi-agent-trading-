import { Activity, Radio, RefreshCw, Wifi, WifiOff } from "lucide-react";
import type { ConnectionStatus, FeedHealth, MarketTick } from "../types/trading";

interface HeaderBarProps {
  connectionStatus: ConnectionStatus;
  mockMode: boolean;
  onToggleMockMode: (enabled: boolean) => void;
  onReconnect: () => void;
  marketTick: MarketTick | null;
  feedHealth: FeedHealth | null;
  wsLatencyMs: number | null;
  lastTickAgeMs: number | null;
  reconnectAttempt: number;
}

const STATUS_STYLES: Record<
  ConnectionStatus,
  { badge: string; dot: string; label: string }
> = {
  OPEN: {
    badge: "border-emerald-500/40 bg-emerald-500/10 text-emerald-400",
    dot: "bg-emerald-400 animate-pulse",
    label: "OPEN",
  },
  CONNECTING: {
    badge: "border-amber-500/40 bg-amber-500/10 text-amber-300",
    dot: "bg-amber-400 animate-ping",
    label: "CONNECTING",
  },
  RECONNECTING: {
    badge: "border-amber-500/40 bg-amber-500/10 text-amber-300",
    dot: "bg-amber-400 animate-pulse",
    label: "RECONNECTING",
  },
  CLOSED: {
    badge: "border-slate-700 bg-slate-800/80 text-slate-400",
    dot: "bg-slate-500",
    label: "CLOSED",
  },
  ERROR: {
    badge: "border-rose-500/40 bg-rose-500/10 text-rose-400",
    dot: "bg-rose-500",
    label: "ERROR",
  },
};

export function HeaderBar({
  connectionStatus,
  mockMode,
  onToggleMockMode,
  onReconnect,
  marketTick,
  feedHealth,
  wsLatencyMs,
  lastTickAgeMs,
  reconnectAttempt,
}: HeaderBarProps) {
  const style = STATUS_STYLES[connectionStatus];
  const spreadAlert = marketTick !== null && marketTick.spread > 3.5;

  return (
    <header className="sticky top-0 z-30 border-b border-slate-800/90 bg-slate-950/95 backdrop-blur">
      <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
        {/* Left: Terminal Identity + Connection Pill */}
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2">
            <Activity className="h-5 w-5 text-amber-400" aria-hidden="true" />
            <div className="leading-tight">
              <h1 className="text-sm font-semibold tracking-wide text-slate-100">
                XAU/USD <span className="text-slate-500">·</span> 6-AGENT DESK
              </h1>
              <p className="text-[11px] text-slate-400">
                LangGraph Execution &amp; Veto Telemetry
              </p>
            </div>
          </div>

          <span
            aria-live="polite"
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold tracking-wider ${style.badge}`}
          >
            <span className={`h-1.5 w-1.5 rounded-full ${style.dot}`} aria-hidden="true" />
            {connectionStatus === "OPEN" ? (
              <Wifi className="h-3 w-3" aria-hidden="true" />
            ) : (
              <WifiOff className="h-3 w-3" aria-hidden="true" />
            )}
            <span>
              {style.label}
              {connectionStatus === "RECONNECTING" && reconnectAttempt > 0
                ? ` #${reconnectAttempt}`
                : ""}
            </span>
          </span>
        </div>

        {/* Center: Live XAU/USD Ticker Strip */}
        <div className="flex flex-wrap items-center gap-4 rounded-lg border border-slate-800 bg-slate-900/70 px-3.5 py-1.5 tabular-mono text-xs">
          <div className="flex items-center gap-1.5">
            <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">
              Bid
            </span>
            <span className="font-semibold text-emerald-400">
              {marketTick ? marketTick.bid.toFixed(2) : "—"}
            </span>
          </div>
          <div className="h-3 w-px bg-slate-800" aria-hidden="true" />
          <div className="flex items-center gap-1.5">
            <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">
              Ask
            </span>
            <span className="font-semibold text-rose-400">
              {marketTick ? marketTick.ask.toFixed(2) : "—"}
            </span>
          </div>
          <div className="h-3 w-px bg-slate-800" aria-hidden="true" />
          <div className="flex items-center gap-1.5">
            <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">
              Spread
            </span>
            <span
              className={`font-semibold ${
                spreadAlert ? "text-rose-400" : "text-slate-200"
              }`}
            >
              {marketTick ? `${marketTick.spread.toFixed(1)}p` : "—"}
            </span>
          </div>
          <div className="h-3 w-px bg-slate-800 hidden sm:block" aria-hidden="true" />
          <div className="hidden sm:flex items-center gap-1.5">
            <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">
              Tick Age
            </span>
            <span
              className={`font-medium ${
                lastTickAgeMs !== null && lastTickAgeMs > 5000
                  ? "text-rose-400"
                  : "text-slate-300"
              }`}
            >
              {lastTickAgeMs !== null ? `${lastTickAgeMs}ms` : "—"}
            </span>
          </div>
          <div className="h-3 w-px bg-slate-800 hidden md:block" aria-hidden="true" />
          <div className="hidden md:flex items-center gap-1.5">
            <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">
              RTT
            </span>
            <span className="text-slate-300">
              {wsLatencyMs !== null ? `${wsLatencyMs}ms` : "—"}
            </span>
          </div>
          {(marketTick?.source || feedHealth?.provider) && (
            <>
              <div className="h-3 w-px bg-slate-800 hidden lg:block" aria-hidden="true" />
              <span className="hidden lg:inline-flex rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-semibold text-slate-300">
                {marketTick?.source ?? feedHealth?.provider}
              </span>
            </>
          )}
        </div>

        {/* Right: Mock Stream Toggle & Reconnect */}
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => onToggleMockMode(!mockMode)}
            aria-pressed={mockMode}
            className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-xs font-medium transition ${
              mockMode
                ? "border-amber-500/50 bg-amber-500/15 text-amber-300 hover:bg-amber-500/20"
                : "border-slate-700 bg-slate-900 text-slate-300 hover:border-slate-600 hover:text-slate-100"
            }`}
          >
            <Radio className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Mock Stream</span>
          </button>

          <button
            type="button"
            onClick={onReconnect}
            disabled={mockMode}
            title="Force WebSocket reconnect"
            className="inline-flex items-center gap-1.5 rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs font-medium text-slate-200 transition hover:border-slate-500 hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${
                connectionStatus === "CONNECTING" || connectionStatus === "RECONNECTING"
                  ? "animate-spin"
                  : ""
              }`}
              aria-hidden="true"
            />
            <span className="hidden sm:inline">Reconnect</span>
          </button>
        </div>
      </div>
    </header>
  );
}
