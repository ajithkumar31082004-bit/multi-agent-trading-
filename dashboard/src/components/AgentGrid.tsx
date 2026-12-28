import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  Loader2,
  ShieldAlert,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import type { AgentState, AgentStatus, VetoGateStatus } from "../types/trading";
import { AGENT_PALETTES, AgentAvatar } from "./AgentAvatar";

interface AgentGridProps {
  agents: AgentState[];
  flashedAgentIds: Record<string, number>;
  vetoStatus?: VetoGateStatus;
  selectedAgentId?: string | null;
  onSelectAgent?: (id: string | null) => void;
  calmMode?: boolean;
}

const STATUS_CONFIG: Record<
  AgentStatus,
  { badge: string; bar: string; label: string }
> = {
  IDLE: {
    badge: "border-slate-700 bg-slate-800/80 text-slate-400",
    bar: "bg-slate-600",
    label: "IDLE",
  },
  ANALYZING: {
    badge: "border-amber-500/40 bg-amber-500/10 text-amber-300",
    bar: "bg-amber-400",
    label: "ANALYZING",
  },
  SIGNAL_LONG: {
    badge: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
    bar: "bg-emerald-500",
    label: "SIGNAL LONG",
  },
  SIGNAL_SHORT: {
    badge: "border-rose-500/40 bg-rose-500/15 text-rose-300",
    bar: "bg-rose-500",
    label: "SIGNAL SHORT",
  },
  APPROVED: {
    badge: "border-emerald-500/40 bg-emerald-500/10 text-emerald-400",
    bar: "bg-emerald-500",
    label: "APPROVED",
  },
  VETOED: {
    badge: "border-rose-500/50 bg-rose-500/20 text-rose-300",
    bar: "bg-rose-500",
    label: "VETOED",
  },
  ERROR: {
    badge: "border-rose-500/50 bg-rose-500/20 text-rose-300",
    bar: "bg-rose-500",
    label: "ERROR",
  },
  STALE: {
    badge: "border-amber-500/40 bg-amber-500/10 text-amber-300",
    bar: "bg-amber-500",
    label: "STALE",
  },
};

function StatusIcon({ status }: { status: AgentStatus }) {
  switch (status) {
    case "ANALYZING":
      return <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />;
    case "SIGNAL_LONG":
      return <TrendingUp className="h-3 w-3" aria-hidden="true" />;
    case "SIGNAL_SHORT":
      return <TrendingDown className="h-3 w-3" aria-hidden="true" />;
    case "APPROVED":
      return <CheckCircle2 className="h-3 w-3" aria-hidden="true" />;
    case "VETOED":
      return <ShieldAlert className="h-3 w-3" aria-hidden="true" />;
    case "ERROR":
    case "STALE":
      return <AlertTriangle className="h-3 w-3" aria-hidden="true" />;
    default:
      return <Bot className="h-3 w-3" aria-hidden="true" />;
  }
}

function formatTime(iso: string): { relative: string; exact: string } {
  const ts = Date.parse(iso);
  if (!Number.isFinite(ts) || ts <= 0) {
    return { relative: "pending", exact: "—" };
  }
  const diffSec = Math.max(0, Math.round((Date.now() - ts) / 1000));
  const relative =
    diffSec < 60
      ? `${diffSec}s ago`
      : diffSec < 3600
      ? `${Math.floor(diffSec / 60)}m ago`
      : `${Math.floor(diffSec / 3600)}h ago`;
  return {
    relative,
    exact: new Date(ts).toISOString().slice(11, 19) + "Z",
  };
}

export function AgentGrid({
  agents,
  flashedAgentIds,
  vetoStatus = "OPEN",
  selectedAgentId = null,
  onSelectAgent,
  calmMode = false,
}: AgentGridProps) {
  return (
    <section aria-label="Specialized Trading Agents">
      <div className="mb-3 flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
          Multi-Agent Fleet ({agents.length}/6 Active Nodes)
        </h2>
        <span className="tabular-mono text-[11px] text-slate-500">
          Tap any agent to highlight on chart
          <span className="hidden sm:inline">
            {" "}· Parallel Analysis → Veto Gate → Risk → Execution
          </span>
        </span>
      </div>

      <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-3">
        {agents.slice(0, 6).map((agent) => {
          const cfg = STATUS_CONFIG[agent.status];
          const confidencePct =
            typeof agent.confidence === "number"
              ? Math.round(Math.max(0, Math.min(1, agent.confidence)) * 100)
              : null;
          const time = formatTime(agent.updatedAt);
          const flashKey = flashedAgentIds[agent.id] ?? 0;
          const isVetoed = agent.status === "VETOED" || agent.status === "ERROR";
          const isSelected = selectedAgentId === agent.id;
          const palette = AGENT_PALETTES[agent.id];

          return (
            <button
              key={`${agent.id}-${flashKey}`}
              type="button"
              onClick={() => onSelectAgent?.(isSelected ? null : agent.id)}
              aria-pressed={isSelected}
              className={`flex w-full flex-col justify-between rounded-xl border bg-slate-900/75 p-4 text-left transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-emerald-400 ${
                isSelected
                  ? "bg-slate-900/95 shadow-lg"
                  : isVetoed
                  ? "border-rose-500/45"
                  : "border-slate-800/90 hover:border-slate-600"
              } ${
                flashKey > 0
                  ? isVetoed
                    ? "animate-border-flash-rose"
                    : "animate-border-flash"
                  : ""
              }`}
              style={
                isSelected && palette
                  ? {
                      borderColor: isVetoed ? "#f43f5e" : palette.ring,
                      boxShadow: `0 0 0 1px ${isVetoed ? "#f43f5e" : palette.ring}`,
                    }
                  : undefined
              }
            >
              <div className="w-full">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-2.5">
                    <AgentAvatar
                      agentId={agent.id}
                      status={agent.status}
                      vetoStatus={vetoStatus}
                      size="md"
                      selected={isSelected}
                      calmMode={calmMode}
                    />
                    <div className="min-w-0">
                      <h3 className="truncate text-sm font-semibold text-slate-100">
                        {agent.name}
                      </h3>
                      <p className="text-[11px] uppercase tracking-wider text-slate-500">
                        {agent.role}
                      </p>
                    </div>
                  </div>
                  <span
                    className={`inline-flex shrink-0 items-center gap-1 rounded-md border px-2 py-0.5 text-[10px] font-bold tracking-wider ${cfg.badge}`}
                  >
                    <StatusIcon status={agent.status} />
                    {cfg.label}
                  </span>
                </div>

                {/* Confidence Bar */}
                <div className="mt-3.5">
                  <div className="mb-1 flex items-center justify-between text-[11px]">
                    <span className="text-slate-500">Confidence</span>
                    <span className="tabular-mono font-medium text-slate-300">
                      {confidencePct !== null ? `${confidencePct}%` : "—"}
                    </span>
                  </div>
                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                    <div
                      className={`h-full rounded-full transition-all duration-300 ${cfg.bar}`}
                      style={{ width: `${confidencePct ?? 0}%` }}
                    />
                  </div>
                </div>

                {/* Latest Message */}
                <p className="mt-3 min-h-[2.5rem] text-xs leading-relaxed text-slate-300">
                  {agent.lastMessage}
                </p>
              </div>

              {/* Footer: Latency + Timestamps */}
              <div className="mt-3 flex w-full items-center justify-between border-t border-slate-800/80 pt-2.5 tabular-mono text-[11px] text-slate-500">
                <span className="rounded bg-slate-800/80 px-1.5 py-0.5 text-slate-300">
                  {typeof agent.latencyMs === "number" ? `${agent.latencyMs}ms` : "—"}
                </span>
                <span title={agent.updatedAt}>
                  {time.relative} <span className="text-slate-600">·</span> {time.exact}
                </span>
              </div>
            </button>
          );
        })}
      </div>
    </section>
  );
}
