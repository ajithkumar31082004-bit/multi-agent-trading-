import { useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Layers,
  ShieldBan,
} from "lucide-react";
import type {
  StrategyCategory,
  StrategyDirection,
  StrategySuiteState,
  StrategyTier,
} from "../types/trading";

interface StrategyMatrixProps {
  strategySuite: StrategySuiteState | null;
}

const TIER_FILTERS: Array<"ALL" | StrategyTier> = ["ALL", "A", "B", "C", "D", "EXP"];

const CATEGORY_FILTERS: Array<{ value: "ALL" | StrategyCategory; label: string }> = [
  { value: "ALL", label: "All" },
  { value: "INSTITUTIONAL", label: "Institutional" },
  { value: "SMC", label: "SMC" },
  { value: "LEVELS", label: "Levels" },
  { value: "PATTERNS", label: "Patterns" },
  { value: "INDICATORS", label: "Indicators" },
  { value: "ALT", label: "Alt" },
];

const TIER_BADGE: Record<StrategyTier, string> = {
  A: "border-emerald-500/45 bg-emerald-500/15 text-emerald-300",
  B: "border-sky-500/45 bg-sky-500/15 text-sky-300",
  C: "border-slate-600/70 bg-slate-800/80 text-slate-300",
  D: "border-amber-500/40 bg-amber-500/10 text-amber-300",
  EXP: "border-violet-500/45 bg-violet-500/15 text-violet-300",
};

const DIR_BADGE: Record<StrategyDirection, string> = {
  LONG: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
  SHORT: "border-rose-500/40 bg-rose-500/15 text-rose-300",
  NEUTRAL: "border-slate-700 bg-slate-900 text-slate-400",
};

function formatStrategyName(name: string): string {
  return name
    .split("_")
    .map((part) => {
      const upper = part.toUpperCase();
      if (["ADR", "SMC", "BOS", "QML", "SR", "CVD", "MA", "FVG", "OB"].includes(upper)) {
        return upper;
      }
      return part.charAt(0).toUpperCase() + part.slice(1);
    })
    .join(" ");
}

export function StrategyMatrix({ strategySuite }: StrategyMatrixProps) {
  const [expanded, setExpanded] = useState(true);
  const [tierFilter, setTierFilter] = useState<"ALL" | StrategyTier>("ALL");
  const [categoryFilter, setCategoryFilter] = useState<"ALL" | StrategyCategory>("ALL");

  const signals = strategySuite?.signals ?? [];

  const filtered = useMemo(() => {
    return signals.filter((s) => {
      if (tierFilter !== "ALL" && s.tier !== tierFilter) return false;
      if (categoryFilter !== "ALL" && s.category !== categoryFilter) return false;
      return true;
    });
  }, [signals, tierFilter, categoryFilter]);

  const counts = useMemo(() => {
    let longCount = 0;
    let shortCount = 0;
    let neutralCount = 0;
    for (const s of signals) {
      if (!s.enabled) continue;
      if (s.direction === "LONG") longCount += 1;
      else if (s.direction === "SHORT") shortCount += 1;
      else neutralCount += 1;
    }
    return { longCount, shortCount, neutralCount };
  }, [signals]);

  const dominantDir = strategySuite?.dominant_direction ?? "NEUTRAL";
  const regime = strategySuite?.active_regime ?? "ranging";
  const confPct = Math.round((strategySuite?.weighted_confidence ?? 0) * 100);
  const score = strategySuite?.confluence_score ?? 0;

  return (
    <section
      aria-label="Strategy Matrix 32 Signals"
      className="overflow-hidden rounded-xl border border-slate-800 bg-slate-900/55 shadow-lg shadow-slate-950/40"
    >
      {/* Collapsible Header Bar */}
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        aria-expanded={expanded}
        className="flex w-full flex-col gap-2.5 px-4 py-3 text-left transition hover:bg-slate-900/80 sm:flex-row sm:items-center sm:justify-between"
      >
        <div className="flex flex-wrap items-center gap-2">
          <Layers className="h-4 w-4 shrink-0 text-sky-400" aria-hidden="true" />
          <h2 className="text-xs font-bold uppercase tracking-wider text-slate-100">
            Strategy Matrix ({signals.length || 32} Signals)
          </h2>
          <span className="rounded border border-sky-500/40 bg-sky-500/10 px-1.5 py-0.5 tabular-mono text-[10px] font-bold uppercase tracking-wider text-sky-300">
            {regime}
          </span>
          <span
            className={`rounded border px-1.5 py-0.5 tabular-mono text-[10px] font-bold uppercase tracking-wider ${DIR_BADGE[dominantDir]}`}
          >
            {dominantDir} · {confPct}% ({score >= 0 ? "+" : ""}
            {score.toFixed(2)})
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-[10px] tabular-mono">
          {strategySuite && (
            <>
              <span className="rounded border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 text-emerald-300">
                L:{counts.longCount}
              </span>
              <span className="rounded border border-rose-500/30 bg-rose-500/10 px-1.5 py-0.5 text-rose-300">
                S:{counts.shortCount}
              </span>
              <span className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-slate-400">
                A/B:{strategySuite.agreeing_ab_count}
              </span>
              {strategySuite.entry_trigger_confirmed && (
                <span className="inline-flex items-center gap-1 rounded border border-emerald-500/35 bg-emerald-500/10 px-1.5 py-0.5 text-emerald-300">
                  <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                  TRIGGER
                </span>
              )}
              {strategySuite.anti_overload_blocked && (
                <span className="inline-flex items-center gap-1 rounded border border-rose-500/40 bg-rose-500/15 px-1.5 py-0.5 text-rose-300">
                  <ShieldBan className="h-3 w-3" aria-hidden="true" />
                  TIER-D BLOCKED
                </span>
              )}
              {strategySuite.adr_exhaustion_warning && (
                <span className="inline-flex items-center gap-1 rounded border border-amber-500/40 bg-amber-500/15 px-1.5 py-0.5 text-amber-300">
                  <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                  ADR &gt; 50%
                </span>
              )}
              {strategySuite.sr_trap_penalized && (
                <span className="rounded border border-amber-500/40 bg-amber-500/10 px-1.5 py-0.5 text-amber-300">
                  S&amp;R TRAP
                </span>
              )}
            </>
          )}
          <span className="inline-flex items-center text-slate-400">
            {expanded ? (
              <ChevronUp className="h-4 w-4" aria-hidden="true" />
            ) : (
              <ChevronDown className="h-4 w-4" aria-hidden="true" />
            )}
          </span>
        </div>
      </button>

      {expanded && (
        <div className="space-y-3 border-t border-slate-800/80 px-4 py-3.5">
          {/* Tier + Category Filter Chips */}
          <div className="flex flex-col gap-2 lg:flex-row lg:items-center lg:justify-between">
            <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter by tier">
              <span className="mr-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                Tier:
              </span>
              {TIER_FILTERS.map((tier) => {
                const active = tierFilter === tier;
                return (
                  <button
                    key={tier}
                    type="button"
                    onClick={() => setTierFilter(tier)}
                    aria-pressed={active}
                    className={`rounded-md border px-2 py-0.5 tabular-mono text-[10px] font-bold transition ${
                      active
                        ? "border-sky-500/60 bg-sky-500/20 text-sky-200"
                        : "border-slate-700/80 bg-slate-950/60 text-slate-400 hover:border-slate-600 hover:text-slate-200"
                    }`}
                  >
                    {tier === "ALL" ? "All" : tier}
                  </button>
                );
              })}
            </div>

            <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter by category">
              <span className="mr-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                Cat:
              </span>
              {CATEGORY_FILTERS.map((cat) => {
                const active = categoryFilter === cat.value;
                return (
                  <button
                    key={cat.value}
                    type="button"
                    onClick={() => setCategoryFilter(cat.value)}
                    aria-pressed={active}
                    className={`rounded-md border px-2 py-0.5 text-[10px] font-medium transition ${
                      active
                        ? "border-emerald-500/55 bg-emerald-500/15 text-emerald-200"
                        : "border-slate-700/80 bg-slate-950/60 text-slate-400 hover:border-slate-600 hover:text-slate-200"
                    }`}
                  >
                    {cat.label}
                  </button>
                );
              })}
            </div>
          </div>

          {/* 32-Strategy Cards Grid */}
          {signals.length === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-800 bg-slate-950/40 px-4 py-6 text-center text-xs text-slate-500">
              Awaiting 32-strategy suite snapshot from backend (or toggle Mock Stream).
            </div>
          ) : filtered.length === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-800 bg-slate-950/40 px-4 py-5 text-center text-xs text-slate-500">
              No strategies match the selected Tier / Category filters.
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
              {filtered.map((sig) => {
                const pct = Math.round(sig.confidence * 100);
                const barColor =
                  sig.direction === "LONG"
                    ? "bg-emerald-500"
                    : sig.direction === "SHORT"
                    ? "bg-rose-500"
                    : "bg-slate-600";
                return (
                  <article
                    key={sig.name}
                    title={sig.reason}
                    className={`min-w-0 rounded-lg border px-2.5 py-2 transition ${
                      !sig.enabled
                        ? "border-slate-800/70 bg-slate-950/35 opacity-55"
                        : sig.direction === "LONG"
                        ? "border-emerald-500/25 bg-slate-950/75"
                        : sig.direction === "SHORT"
                        ? "border-rose-500/25 bg-slate-950/75"
                        : "border-slate-800 bg-slate-950/55"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-1.5">
                      <div className="min-w-0">
                        <div className="truncate text-[11px] font-semibold text-slate-100">
                          {formatStrategyName(sig.name)}
                        </div>
                        <div className="mt-0.5 flex flex-wrap items-center gap-1 tabular-mono text-[9px] text-slate-500">
                          <span>{sig.category}</span>
                          <span>·</span>
                          <span>w={sig.weight.toFixed(1)}</span>
                          <span>·</span>
                          <span>{sig.regime_fit}</span>
                        </div>
                      </div>
                      <span
                        className={`shrink-0 rounded border px-1 py-0.5 tabular-mono text-[9px] font-bold ${TIER_BADGE[sig.tier]}`}
                      >
                        {sig.tier}
                      </span>
                    </div>

                    <div className="mt-2 flex items-center justify-between gap-2">
                      <span
                        className={`rounded border px-1.5 py-0.5 tabular-mono text-[9px] font-bold uppercase tracking-wider ${DIR_BADGE[sig.direction]}`}
                      >
                        {sig.direction}
                      </span>
                      <span className="tabular-mono text-[10px] font-semibold text-slate-300">
                        {pct}%
                      </span>
                    </div>

                    <div className="mt-1.5 h-1 w-full overflow-hidden rounded-full bg-slate-800">
                      <div
                        className={`h-full rounded-full transition-all duration-500 ${barColor}`}
                        style={{ width: `${Math.max(sig.direction === "NEUTRAL" ? 4 : 8, pct)}%` }}
                      />
                    </div>

                    <p className="mt-1.5 truncate text-[10px] text-slate-400">
                      {sig.reason}
                    </p>
                  </article>
                );
              })}
            </div>
          )}

          {strategySuite?.summary && (
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800/70 pt-2 tabular-mono text-[10px] text-slate-500">
              <span className="min-w-0 truncate">{strategySuite.summary}</span>
              <span className="shrink-0">
                TF: {strategySuite.timeframe} · {filtered.length}/{signals.length} shown
              </span>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
