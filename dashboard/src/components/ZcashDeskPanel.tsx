import { useState } from "react";
import {
  ChevronDown,
  ChevronUp,
  Flame,
  Play,
  RotateCcw,
  ShieldCheck,
} from "lucide-react";
import type { ZcashDeskState, ZcashStaffStatus } from "../types/trading";

interface ZcashDeskPanelProps {
  desk: ZcashDeskState | null;
  onTestRun: (reset?: boolean) => void;
  onReset: () => void;
}

const STATUS_BADGE: Record<ZcashStaffStatus, string> = {
  IDLE: "border-slate-700 bg-slate-900 text-slate-400",
  ACTIVE: "border-emerald-500/50 bg-emerald-500/15 text-emerald-300",
  FIRED: "border-rose-500/55 bg-rose-500/20 text-rose-300",
  "DONE FOR DAY": "border-sky-500/45 bg-sky-500/15 text-sky-300",
};

export function ZcashDeskPanel({ desk, onTestRun, onReset }: ZcashDeskPanelProps) {
  const [expanded, setExpanded] = useState(true);

  const equity = desk?.paperEquity ?? 80.0;
  const startEquity = desk?.startEquity ?? 80.0;
  const unreal = desk?.unrealizedPnl ?? 0;
  const realized = desk?.realizedPnl ?? 0;
  const latestFired =
    desk && desk.recentFiredEvents.length > 0
      ? desk.recentFiredEvents[desk.recentFiredEvents.length - 1]
      : null;

  return (
    <section
      aria-label="ZEC 75x 8-Leg Paper Desk"
      className="overflow-hidden rounded-xl border border-amber-500/25 bg-slate-900/55 shadow-lg shadow-slate-950/40"
    >
      {/* Header */}
      <div className="flex flex-col gap-2.5 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          aria-expanded={expanded}
          className="flex flex-wrap items-center gap-2 text-left"
        >
          <Flame className="h-4 w-4 shrink-0 text-amber-400" aria-hidden="true" />
          <h2 className="text-xs font-bold uppercase tracking-wider text-slate-100">
            ZEC 75x 8-Leg Desk
          </h2>
          <span className="inline-flex items-center gap-1 rounded border border-emerald-500/40 bg-emerald-500/10 px-1.5 py-0.5 tabular-mono text-[10px] font-bold text-emerald-300">
            <ShieldCheck className="h-3 w-3" aria-hidden="true" />
            PAPER ONLY
          </span>
          {desk?.stoppedForDay && (
            <span className="rounded border border-rose-500/50 bg-rose-500/15 px-1.5 py-0.5 tabular-mono text-[10px] font-bold text-rose-300">
              STOPPED FOR DAY (BOSS DONE)
            </span>
          )}
          <span className="tabular-mono text-[11px] font-semibold text-amber-200">
            ${equity.toFixed(2)}
            <span className="ml-1 text-[10px] text-slate-400">
              (start ${startEquity.toFixed(0)})
            </span>
          </span>
          {expanded ? (
            <ChevronUp className="h-4 w-4 text-slate-400" aria-hidden="true" />
          ) : (
            <ChevronDown className="h-4 w-4 text-slate-400" aria-hidden="true" />
          )}
        </button>

        <div className="flex flex-wrap items-center gap-2">
          {desk && (
            <span className="tabular-mono text-[10px] text-slate-400">
              Legs: <strong className="text-slate-100">{desk.activeLegCount}/8</strong>
              {desk.direction ? ` · ${desk.direction}` : ""}
              {desk.trailDistancePct !== null
                ? ` · Trail ${desk.trailDistancePct.toFixed(2)}%`
                : ""}
            </span>
          )}
          <button
            type="button"
            onClick={() => onTestRun(desk?.stoppedForDay)}
            className="inline-flex items-center gap-1 rounded-md border border-amber-500/45 bg-amber-500/15 px-2.5 py-1 text-[11px] font-semibold text-amber-200 transition hover:bg-amber-500/25"
          >
            <Play className="h-3 w-3" aria-hidden="true" />
            Test ZEC Run
          </button>
          <button
            type="button"
            onClick={onReset}
            aria-label="Reset ZEC Paper Desk"
            className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] font-medium text-slate-300 transition hover:text-slate-100"
          >
            <RotateCcw className="h-3 w-3" aria-hidden="true" />
            Reset
          </button>
        </div>
      </div>

      {expanded && (
        <div className="space-y-3 border-t border-slate-800/80 px-4 py-3.5">
          {/* Telemetry Summary Row */}
          <div className="grid grid-cols-2 gap-2 text-[10px] tabular-mono sm:grid-cols-4 lg:grid-cols-6">
            <div className="rounded-lg border border-slate-800 bg-slate-950/60 px-2.5 py-1.5">
              <div className="text-slate-500">MARK / PIVOT</div>
              <div className="mt-0.5 font-semibold text-slate-200">
                {desk?.lastPrice ? `$${desk.lastPrice.toFixed(3)}` : "—"} /{" "}
                {desk?.pivotPrice ? `$${desk.pivotPrice.toFixed(3)}` : "—"}
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950/60 px-2.5 py-1.5">
              <div className="text-slate-500">UNREALIZED PnL</div>
              <div
                className={`mt-0.5 font-semibold ${
                  unreal > 0
                    ? "text-emerald-300"
                    : unreal < 0
                    ? "text-rose-300"
                    : "text-slate-300"
                }`}
              >
                {unreal >= 0 ? "+" : ""}${unreal.toFixed(2)}
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950/60 px-2.5 py-1.5">
              <div className="text-slate-500">REALIZED PnL</div>
              <div
                className={`mt-0.5 font-semibold ${
                  realized > 0
                    ? "text-emerald-300"
                    : realized < 0
                    ? "text-rose-300"
                    : "text-slate-300"
                }`}
              >
                {realized >= 0 ? "+" : ""}${realized.toFixed(2)}
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950/60 px-2.5 py-1.5">
              <div className="text-slate-500">BEST / TRAIL STOP</div>
              <div className="mt-0.5 font-semibold text-slate-200">
                {desk?.bestPrice ? `$${desk.bestPrice.toFixed(3)}` : "—"} /{" "}
                {desk?.stopPrice ? `$${desk.stopPrice.toFixed(3)}` : "—"}
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950/60 px-2.5 py-1.5">
              <div className="text-slate-500">NEXT PYRAMID</div>
              <div className="mt-0.5 font-semibold text-sky-300">
                {desk?.nextPyramidPrice ? `$${desk.nextPyramidPrice.toFixed(3)}` : "—"}
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950/60 px-2.5 py-1.5">
              <div className="text-slate-500">FEES / SLIP</div>
              <div className="mt-0.5 font-semibold text-slate-300">
                ${(desk?.totalFeesUsd ?? 0).toFixed(2)} / $
                {(desk?.totalSlippageUsd ?? 0).toFixed(2)}
              </div>
            </div>
          </div>

          {/* 8 Staff Member Cards */}
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-8">
            {(
              desk?.staff ??
              [
                "Analyst",
                "Trader",
                "Risk",
                "Broker",
                "Quant",
                "Research",
                "Assistant",
                "Boss",
              ].map((role, legIndex) => ({
                legIndex,
                role,
                status: "IDLE" as const,
                lastPnl: null,
                activeLeg: null,
              }))
            ).map((member) => (
              <div
                key={member.role}
                className={`min-w-0 rounded-lg border px-2.5 py-2 transition ${
                  member.status === "ACTIVE"
                    ? "border-emerald-500/45 bg-emerald-500/5"
                    : member.status === "FIRED"
                    ? "border-rose-500/45 bg-rose-500/5"
                    : member.status === "DONE FOR DAY"
                    ? "border-sky-500/35 bg-sky-500/5"
                    : "border-slate-800 bg-slate-950/55"
                }`}
              >
                <div className="flex items-center justify-between gap-1">
                  <span className="tabular-mono text-[9px] font-bold text-slate-500">
                    L{member.legIndex + 1}
                  </span>
                  <span
                    className={`truncate rounded border px-1 py-0.5 tabular-mono text-[8px] font-bold ${STATUS_BADGE[member.status]}`}
                  >
                    {member.status === "DONE FOR DAY" ? "DONE" : member.status}
                  </span>
                </div>
                <div className="mt-1 truncate text-[11px] font-semibold text-slate-100">
                  {member.role}
                </div>
                <div className="mt-0.5 truncate tabular-mono text-[9px] text-slate-400">
                  {member.activeLeg
                    ? `$${member.activeLeg.entry_fill.toFixed(2)} (${member.activeLeg.margin_usd.toFixed(1)})`
                    : member.lastPnl !== null
                    ? `${member.lastPnl >= 0 ? "+" : ""}$${member.lastPnl.toFixed(2)}`
                    : "Standby"}
                </div>
              </div>
            ))}
          </div>

          {/* Fired Alert Banner */}
          {latestFired && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-950/35 px-3 py-2 tabular-mono text-[11px] text-rose-200">
              {latestFired.message}
            </div>
          )}

          {/* Rules Footer */}
          <div className="flex flex-wrap items-center justify-between gap-2 tabular-mono text-[10px] text-slate-500">
            <span>
              Turn: 0.155% · Step: +0.274% · 1-Leg Stop: 0.465% · Multi-Leg Trail: 0.543%
            </span>
            <span>
              Simulated Taker Fee: {desk?.takerFeePct ?? 0.05}% · Slippage:{" "}
              {desk?.slippagePct ?? 0.02}%
            </span>
          </div>
        </div>
      )}
    </section>
  );
}
