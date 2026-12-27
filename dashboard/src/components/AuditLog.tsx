import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowDownToLine,
  Check,
  ChevronDown,
  ChevronRight,
  Code2,
  Copy,
  Download,
  ScrollText,
  Search,
} from "lucide-react";
import type { AuditEvent, AuditSeverity } from "../types/trading";

interface AuditLogProps {
  events: AuditEvent[];
  archivedCount: number;
  fullState: Record<string, unknown>;
}

const SEVERITY_FILTERS: Array<"ALL" | AuditSeverity> = [
  "ALL",
  "INFO",
  "WARN",
  "CRITICAL",
  "VETO",
];

const SEVERITY_STYLES: Record<AuditSeverity, string> = {
  INFO: "border-slate-700 bg-slate-800/80 text-slate-300",
  WARN: "border-amber-500/40 bg-amber-500/15 text-amber-300",
  CRITICAL: "border-rose-500/50 bg-rose-500/20 text-rose-300",
  VETO: "border-rose-500/60 bg-rose-500/25 text-rose-200 font-bold",
};

export function AuditLog({ events, archivedCount, fullState }: AuditLogProps) {
  const [viewMode, setViewMode] = useState<"events" | "json">("events");
  const [severityFilter, setSeverityFilter] = useState<"ALL" | AuditSeverity>("ALL");
  const [sourceFilter, setSourceFilter] = useState<string>("ALL");
  const [searchQuery, setSearchQuery] = useState("");
  const [autoScroll, setAutoScroll] = useState(true);
  const [expandedIds, setExpandedIds] = useState<Set<string>>(() => new Set());
  const [copiedJson, setCopiedJson] = useState(false);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  const sources = useMemo(() => {
    const uniq = new Set<string>();
    for (const ev of events) {
      uniq.add(ev.source);
    }
    return ["ALL", ...Array.from(uniq).sort()];
  }, [events]);

  const filtered = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return events.filter((ev) => {
      if (severityFilter !== "ALL" && ev.severity !== severityFilter) {
        return false;
      }
      if (sourceFilter !== "ALL" && ev.source !== sourceFilter) {
        return false;
      }
      if (!q) return true;
      return (
        ev.source.toLowerCase().includes(q) ||
        ev.eventType.toLowerCase().includes(q) ||
        ev.summary.toLowerCase().includes(q) ||
        String(ev.seq).includes(q)
      );
    });
  }, [events, severityFilter, sourceFilter, searchQuery]);

  const fullStateJson = useMemo(() => JSON.stringify(fullState, null, 2), [fullState]);

  useEffect(() => {
    if (viewMode !== "events" || !autoScroll || !scrollRef.current) return;
    scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
  }, [filtered.length, autoScroll, viewMode]);

  const handleScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    if (distanceFromBottom > 48 && autoScroll) {
      setAutoScroll(false);
    } else if (distanceFromBottom <= 16 && !autoScroll) {
      setAutoScroll(true);
    }
  };

  const toggleExpand = (id: string) => {
    setExpandedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const exportJsonl = () => {
    const lines = events.map((ev) => JSON.stringify(ev)).join("\n");
    const blob = new Blob([lines + (lines ? "\n" : "")], {
      type: "application/x-ndjson",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `xauusd-audit-${new Date().toISOString().replace(/[:.]/g, "-")}.jsonl`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  const copyFullJson = async () => {
    try {
      await navigator.clipboard.writeText(fullStateJson);
      setCopiedJson(true);
      window.setTimeout(() => setCopiedJson(false), 1500);
    } catch {
      // Clipboard API unavailable
    }
  };

  return (
    <section
      aria-label="Append-Only Audit Log"
      className="rounded-xl border border-slate-800/90 bg-slate-900/65"
    >
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 px-4 py-3">
        <div className="flex flex-wrap items-center gap-2">
          <ScrollText className="h-4 w-4 text-slate-400" aria-hidden="true" />
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Immutable Audit Log
          </h2>
          <span className="tabular-mono rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">
            {filtered.length} / {events.length}
          </span>
          {archivedCount > 0 && (
            <span className="tabular-mono rounded border border-amber-500/30 bg-amber-500/10 px-1.5 py-0.5 text-[10px] text-amber-300">
              +{archivedCount} earlier archived
            </span>
          )}

          {/* View Mode Toggle: Audit Stream vs Full JSON State */}
          <div className="ml-1 inline-flex rounded-md border border-slate-800 bg-slate-950 p-0.5">
            <button
              type="button"
              onClick={() => setViewMode("events")}
              aria-pressed={viewMode === "events"}
              className={`rounded px-2 py-0.5 text-[10px] font-semibold tracking-wider transition ${
                viewMode === "events"
                  ? "bg-slate-800 text-slate-100"
                  : "text-slate-500 hover:text-slate-300"
              }`}
            >
              Audit Stream
            </button>
            <button
              type="button"
              onClick={() => setViewMode("json")}
              aria-pressed={viewMode === "json"}
              className={`inline-flex items-center gap-1 rounded px-2 py-0.5 text-[10px] font-semibold tracking-wider transition ${
                viewMode === "json"
                  ? "bg-emerald-500/15 text-emerald-300"
                  : "text-slate-500 hover:text-slate-300"
              }`}
            >
              <Code2 className="h-3 w-3" aria-hidden="true" />
              Full JSON State
            </button>
          </div>
        </div>

        {viewMode === "events" ? (
          <div className="flex flex-wrap items-center gap-2">
            {/* Severity Filter Chips */}
            <div role="group" aria-label="Filter by severity" className="flex items-center gap-1">
              {SEVERITY_FILTERS.map((sev) => {
                const active = severityFilter === sev;
                return (
                  <button
                    key={sev}
                    type="button"
                    onClick={() => setSeverityFilter(sev)}
                    aria-pressed={active}
                    className={`rounded-md border px-2 py-1 text-[10px] font-semibold tracking-wider transition ${
                      active
                        ? "border-emerald-500/50 bg-emerald-500/15 text-emerald-300"
                        : "border-slate-800 bg-slate-950/60 text-slate-400 hover:border-slate-700 hover:text-slate-200"
                    }`}
                  >
                    {sev}
                  </button>
                );
              })}
            </div>

            {/* Individual Agent/Node Filter */}
            <select
              value={sourceFilter}
              onChange={(e) => setSourceFilter(e.target.value)}
              aria-label="Filter by agent or node"
              className="rounded-md border border-slate-800 bg-slate-950 px-2 py-1 tabular-mono text-[11px] text-slate-300 focus:border-emerald-500/60 focus:outline-none focus:ring-1 focus:ring-emerald-500/40"
            >
              {sources.map((src) => (
                <option key={src} value={src}>
                  {src === "ALL" ? "All Nodes" : src}
                </option>
              ))}
            </select>

            {/* Search */}
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-500"
                aria-hidden="true"
              />
              <input
                type="search"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search source / event..."
                aria-label="Search audit log"
                className="w-40 rounded-md border border-slate-800 bg-slate-950 py-1 pl-8 pr-2.5 text-xs text-slate-200 placeholder:text-slate-600 focus:border-emerald-500/60 focus:outline-none focus:ring-1 focus:ring-emerald-500/40 sm:w-48"
              />
            </div>

            {/* Auto-scroll toggle */}
            <button
              type="button"
              onClick={() => setAutoScroll((v) => !v)}
              aria-pressed={autoScroll}
              className={`inline-flex items-center gap-1 rounded-md border px-2.5 py-1 text-[11px] font-medium transition ${
                autoScroll
                  ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
                  : "border-slate-700 bg-slate-950 text-slate-400 hover:text-slate-200"
              }`}
            >
              <ArrowDownToLine className="h-3 w-3" aria-hidden="true" />
              Auto-scroll
            </button>

            {/* Export JSONL */}
            <button
              type="button"
              onClick={exportJsonl}
              disabled={events.length === 0}
              className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1 text-[11px] font-medium text-slate-200 transition hover:border-slate-500 hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <Download className="h-3 w-3" aria-hidden="true" />
              Export JSONL
            </button>
          </div>
        ) : (
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => void copyFullJson()}
              className="inline-flex items-center gap-1.5 rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1 text-[11px] font-medium text-slate-200 transition hover:border-slate-500 hover:bg-slate-800"
            >
              {copiedJson ? (
                <Check className="h-3 w-3 text-emerald-400" aria-hidden="true" />
              ) : (
                <Copy className="h-3 w-3" aria-hidden="true" />
              )}
              {copiedJson ? "Copied JSON" : "Copy State JSON"}
            </button>
          </div>
        )}
      </div>

      {/* Body: Either Scrollable Audit Stream or Full JSON State Inspector */}
      {viewMode === "json" ? (
        <div className="max-h-[420px] overflow-auto bg-slate-950/90 p-4">
          <pre className="tabular-mono whitespace-pre-wrap text-[11px] leading-relaxed text-emerald-200/90">
            {fullStateJson}
          </pre>
        </div>
      ) : (
        <div
          ref={scrollRef}
          onScroll={handleScroll}
          className="max-h-[380px] overflow-y-auto divide-y divide-slate-800/70"
        >
          {filtered.length === 0 ? (
            <div className="px-4 py-10 text-center text-xs text-slate-500">
              No audit events match the current filter. Connect to the backend or enable{" "}
              <span className="font-semibold text-amber-400">Mock Stream</span>.
            </div>
          ) : (
            filtered.map((ev) => {
              const expanded = expandedIds.has(ev.id);
              const hasPayload = ev.payload && Object.keys(ev.payload).length > 0;
              const timeLabel = ev.timestamp.includes("T")
                ? ev.timestamp.slice(11, 23) + "Z"
                : ev.timestamp;

              return (
                <div
                  key={ev.id}
                  className={`text-xs transition ${
                    ev.severity === "VETO" ? "bg-rose-950/20" : "hover:bg-slate-800/35"
                  }`}
                >
                  <div className="flex items-start gap-2.5 px-4 py-2">
                    <button
                      type="button"
                      disabled={!hasPayload}
                      onClick={() => toggleExpand(ev.id)}
                      aria-expanded={expanded}
                      aria-label={expanded ? "Collapse payload" : "Expand payload"}
                      className="mt-0.5 rounded p-0.5 text-slate-500 hover:bg-slate-800 hover:text-slate-200 disabled:opacity-25 disabled:hover:bg-transparent"
                    >
                      {expanded ? (
                        <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                      ) : (
                        <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                      )}
                    </button>

                    <span className="tabular-mono w-10 shrink-0 text-[11px] text-slate-500">
                      #{ev.seq}
                    </span>
                    <span className="tabular-mono w-[92px] shrink-0 text-[11px] text-slate-400">
                      {timeLabel}
                    </span>
                    <span
                      className={`w-[68px] shrink-0 rounded border px-1.5 py-0.5 text-center text-[10px] tracking-wider ${SEVERITY_STYLES[ev.severity]}`}
                    >
                      {ev.severity}
                    </span>
                    <span className="tabular-mono hidden w-36 shrink-0 truncate text-[11px] text-slate-400 md:inline">
                      {ev.source}
                    </span>
                    <span className="tabular-mono hidden w-32 shrink-0 truncate text-[11px] text-slate-300 lg:inline">
                      {ev.eventType}
                    </span>
                    <span className="min-w-0 flex-1 text-slate-200">{ev.summary}</span>
                  </div>

                  {expanded && hasPayload && (
                    <div className="border-t border-slate-800/70 bg-slate-950/90 px-12 py-2.5">
                      <pre className="tabular-mono overflow-x-auto whitespace-pre-wrap text-[11px] leading-relaxed text-slate-300">
                        {JSON.stringify(ev.payload, null, 2)}
                      </pre>
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      )}
    </section>
  );
}
