import { useState } from "react";
import {
  ArrowDownRight,
  ArrowUpRight,
  Check,
  Copy,
  Layers,
  MinusCircle,
  ShieldCheck,
} from "lucide-react";
import type { ExecutionOrderState } from "../types/trading";

interface OrderFeedProps {
  orders: ExecutionOrderState[];
}

function actionBadge(action: ExecutionOrderState["action"]) {
  if (action === "BUY") {
    return {
      cls: "border-emerald-500/50 bg-emerald-500/15 text-emerald-300",
      icon: <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />,
    };
  }
  if (action === "SELL") {
    return {
      cls: "border-rose-500/50 bg-rose-500/15 text-rose-300",
      icon: <ArrowDownRight className="h-3.5 w-3.5" aria-hidden="true" />,
    };
  }
  return {
    cls: "border-slate-700 bg-slate-800/80 text-slate-300",
    icon: <MinusCircle className="h-3.5 w-3.5" aria-hidden="true" />,
  };
}

function statusBadge(status: ExecutionOrderState["brokerStatus"]) {
  if (status === "FILLED" || status === "ACCEPTED") {
    return "border-emerald-500/40 bg-emerald-500/10 text-emerald-300";
  }
  if (status === "DUPLICATE_IGNORED") {
    return "border-amber-500/40 bg-amber-500/10 text-amber-300";
  }
  return "border-rose-500/40 bg-rose-500/10 text-rose-300";
}

function fmtPrice(val?: number | null): string {
  return typeof val === "number" && Number.isFinite(val) ? val.toFixed(2) : "—";
}

export function OrderFeed({ orders }: OrderFeedProps) {
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const latest = orders.length > 0 ? orders[orders.length - 1] ?? null : null;
  const recentReversed = [...orders].reverse().slice(0, 8);

  const copyKey = async (key: string) => {
    try {
      await navigator.clipboard.writeText(key);
      setCopiedKey(key);
      window.setTimeout(() => setCopiedKey(null), 1500);
    } catch {
      // Clipboard API unavailable in restricted contexts
    }
  };

  return (
    <section
      aria-label="Execution Order Feed"
      className="rounded-xl border border-slate-800/90 bg-slate-900/65"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 px-4 py-3">
        <div className="flex items-center gap-2">
          <Layers className="h-4 w-4 text-emerald-400" aria-hidden="true" />
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Execution Order Feed (Append-Only)
          </h2>
          <span className="tabular-mono rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">
            {orders.length}
          </span>
        </div>
        {latest && (
          <span className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-950 px-2 py-0.5 tabular-mono text-[10px] uppercase tracking-wider text-slate-300">
            <ShieldCheck className="h-3 w-3 text-emerald-400" aria-hidden="true" />
            {latest.mode} · {latest.brokerProvider}
          </span>
        )}
      </div>

      {!latest ? (
        <div className="px-4 py-8 text-center text-xs text-slate-500">
          No <code className="tabular-mono text-slate-400">ExecutionOrder</code> emitted yet.
          Run a backend scenario or enable{" "}
          <span className="font-semibold text-amber-400">Mock Stream</span>.
        </div>
      ) : (
        <div className="p-4 space-y-4">
          {/* Highlighted Latest ExecutionOrder Card */}
          <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <span
                  className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-xs font-bold tracking-wider ${actionBadge(latest.action).cls}`}
                >
                  {actionBadge(latest.action).icon}
                  {latest.action}
                </span>
                <span className="tabular-mono text-xs font-semibold text-slate-200">
                  {latest.symbol} · {latest.orderType}
                </span>
                <span
                  className={`rounded border px-2 py-0.5 text-[10px] font-bold tracking-wider ${statusBadge(latest.brokerStatus)}`}
                >
                  {latest.brokerStatus}
                </span>
              </div>

              <button
                type="button"
                onClick={() => void copyKey(latest.idempotencyKey)}
                title="Copy idempotency key"
                className="inline-flex items-center gap-1.5 rounded border border-slate-800 bg-slate-900 px-2 py-1 tabular-mono text-[10px] text-slate-300 transition hover:border-slate-600 hover:text-slate-100"
              >
                {copiedKey === latest.idempotencyKey ? (
                  <Check className="h-3 w-3 text-emerald-400" aria-hidden="true" />
                ) : (
                  <Copy className="h-3 w-3 text-slate-500" aria-hidden="true" />
                )}
                <span>KEY: {latest.idempotencyKey}</span>
              </button>
            </div>

            {/* Key Execution Numbers Grid */}
            <div className="mt-3 grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
              <div className="rounded border border-slate-800/80 bg-slate-900/60 px-2.5 py-2">
                <div className="text-[10px] uppercase tracking-wider text-slate-500">
                  Entry Price
                </div>
                <div className="mt-0.5 tabular-mono text-sm font-semibold text-slate-100">
                  {fmtPrice(latest.entry)}
                </div>
              </div>
              <div className="rounded border border-slate-800/80 bg-slate-900/60 px-2.5 py-2">
                <div className="text-[10px] uppercase tracking-wider text-slate-500">
                  ATR-Adj. SL
                </div>
                <div className="mt-0.5 tabular-mono text-sm font-semibold text-rose-300">
                  {fmtPrice(latest.stopLoss)}
                  {typeof latest.atrBufferUsd === "number" && (
                    <span className="ml-1 text-[10px] font-normal text-slate-400">
                      (±${latest.atrBufferUsd.toFixed(2)})
                    </span>
                  )}
                </div>
              </div>
              <div className="rounded border border-slate-800/80 bg-slate-900/60 px-2.5 py-2">
                <div className="text-[10px] uppercase tracking-wider text-slate-500">
                  Take Profit
                </div>
                <div className="mt-0.5 tabular-mono text-sm font-semibold text-emerald-300">
                  {fmtPrice(latest.takeProfit)}
                </div>
              </div>
              <div className="rounded border border-slate-800/80 bg-slate-900/60 px-2.5 py-2">
                <div className="text-[10px] uppercase tracking-wider text-slate-500">
                  Lot Size
                </div>
                <div className="mt-0.5 tabular-mono text-sm font-semibold text-slate-100">
                  {latest.lotSize.toFixed(2)}
                </div>
              </div>
              <div className="rounded border border-slate-800/80 bg-slate-900/60 px-2.5 py-2">
                <div className="text-[10px] uppercase tracking-wider text-slate-500">
                  R:R Ratio
                </div>
                <div className="mt-0.5 tabular-mono text-sm font-semibold text-amber-300">
                  {typeof latest.rrRatio === "number" ? `1:${latest.rrRatio.toFixed(2)}` : "—"}
                </div>
              </div>
              <div className="rounded border border-slate-800/80 bg-slate-900/60 px-2.5 py-2">
                <div className="text-[10px] uppercase tracking-wider text-slate-500">
                  Risk %
                </div>
                <div className="mt-0.5 tabular-mono text-sm font-semibold text-slate-100">
                  {typeof latest.riskPct === "number" ? `${latest.riskPct.toFixed(2)}%` : "—"}
                </div>
              </div>
            </div>

            <p className="mt-2.5 text-xs text-slate-400">{latest.summary}</p>
          </div>

          {/* Compact Append-Only Recent Order History */}
          {recentReversed.length > 1 && (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-[11px]">
                <thead className="border-b border-slate-800 text-[10px] uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="py-1.5 pr-3">Time (UTC)</th>
                    <th className="py-1.5 pr-3">Action</th>
                    <th className="py-1.5 pr-3">Status</th>
                    <th className="py-1.5 pr-3">Lots</th>
                    <th className="py-1.5 pr-3">Entry</th>
                    <th className="py-1.5 pr-3">SL</th>
                    <th className="py-1.5 pr-3">TP</th>
                    <th className="py-1.5">Idempotency Key</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60 tabular-mono">
                  {recentReversed.map((ord) => (
                    <tr key={`${ord.id}-${ord.executedAtUtc}`} className="hover:bg-slate-800/30">
                      <td className="py-1.5 pr-3 text-slate-400">
                        {ord.executedAtUtc.includes("T")
                          ? ord.executedAtUtc.slice(11, 19) + "Z"
                          : ord.executedAtUtc}
                      </td>
                      <td className="py-1.5 pr-3 font-semibold text-slate-200">{ord.action}</td>
                      <td className="py-1.5 pr-3">
                        <span
                          className={`rounded border px-1.5 py-0.5 text-[9px] font-bold ${statusBadge(ord.brokerStatus)}`}
                        >
                          {ord.brokerStatus}
                        </span>
                      </td>
                      <td className="py-1.5 pr-3 text-slate-200">{ord.lotSize.toFixed(2)}</td>
                      <td className="py-1.5 pr-3 text-slate-200">{fmtPrice(ord.entry)}</td>
                      <td className="py-1.5 pr-3 text-rose-300">{fmtPrice(ord.stopLoss)}</td>
                      <td className="py-1.5 pr-3 text-emerald-300">{fmtPrice(ord.takeProfit)}</td>
                      <td className="py-1.5 text-slate-400">{ord.idempotencyKey}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
