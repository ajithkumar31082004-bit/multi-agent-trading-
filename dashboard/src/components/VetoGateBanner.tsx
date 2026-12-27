import { useEffect, useState } from "react";
import { AlertOctagon, Clock, ShieldCheck } from "lucide-react";
import type { VetoGateState } from "../types/trading";

interface VetoGateBannerProps {
  vetoGate: VetoGateState;
}

function formatRemainingCooldown(cooldownUntil?: string): string | null {
  if (!cooldownUntil) return null;
  const target = Date.parse(cooldownUntil);
  if (!Number.isFinite(target)) return null;
  const diffMs = Math.max(0, target - Date.now());
  const secs = Math.ceil(diffMs / 1000);
  const mm = Math.floor(secs / 60);
  const ss = secs % 60;
  return `${String(mm).padStart(2, "0")}:${String(ss).padStart(2, "0")}`;
}

function formatUtcLocal(iso: string): { utc: string; local: string } {
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) {
    return { utc: iso, local: iso };
  }
  return {
    utc: dt.toISOString().replace("T", " ").slice(0, 19) + " UTC",
    local: dt.toLocaleTimeString([], { hour12: false }),
  };
}

export function VetoGateBanner({ vetoGate }: VetoGateBannerProps) {
  const [cooldownText, setCooldownText] = useState<string | null>(() =>
    formatRemainingCooldown(vetoGate.cooldownUntil)
  );

  useEffect(() => {
    if (vetoGate.status !== "COOLDOWN" || !vetoGate.cooldownUntil) {
      setCooldownText(null);
      return;
    }
    const update = () => setCooldownText(formatRemainingCooldown(vetoGate.cooldownUntil));
    update();
    const id = window.setInterval(update, 250);
    return () => window.clearInterval(id);
  }, [vetoGate.status, vetoGate.cooldownUntil]);

  const times = formatUtcLocal(vetoGate.updatedAt);

  if (vetoGate.status === "OPEN") {
    return (
      <section
        aria-label="Deterministic Veto Gate Status"
        className="border-b border-emerald-500/30 bg-emerald-950/40"
      >
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-2 px-4 py-2 sm:px-6">
          <div className="flex items-center gap-2 text-emerald-400">
            <ShieldCheck className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span className="text-xs font-semibold tracking-wider">
              DETERMINISTIC VETO GATE: PASSED — Execution Permitted
            </span>
          </div>
          <span className="tabular-mono text-[11px] text-emerald-300/75">
            Last check: {times.utc}
          </span>
        </div>
      </section>
    );
  }

  if (vetoGate.status === "COOLDOWN") {
    return (
      <section
        role="status"
        aria-label="Deterministic Veto Gate Cooldown"
        className="border-b border-amber-500/40 bg-amber-950/45"
      >
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-start gap-2.5 text-amber-300">
            <Clock className="mt-0.5 h-5 w-5 shrink-0 animate-pulse" aria-hidden="true" />
            <div className="space-y-0.5">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs font-bold tracking-wider">
                  VETO GATE: COOLDOWN
                </span>
                {vetoGate.ruleId && (
                  <span className="tabular-mono rounded border border-amber-500/40 bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-semibold">
                    {vetoGate.ruleId}
                  </span>
                )}
              </div>
              <p className="text-xs text-amber-100/90">
                {vetoGate.reason || "Stabilization window active before re-arming execution."}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-4 tabular-mono text-xs">
            {cooldownText && (
              <div className="rounded border border-amber-500/40 bg-amber-500/15 px-2.5 py-1 text-amber-200">
                <span className="mr-1.5 text-[10px] uppercase tracking-wider text-amber-400">
                  Remaining
                </span>
                <span className="font-bold">{cooldownText}</span>
              </div>
            )}
            <span className="text-[11px] text-amber-200/75">{times.utc}</span>
          </div>
        </div>
      </section>
    );
  }

  const ruleList =
    vetoGate.triggeredRules && vetoGate.triggeredRules.length > 0
      ? vetoGate.triggeredRules
      : vetoGate.ruleId
      ? [vetoGate.ruleId]
      : [];

  const reasonList =
    vetoGate.reasons && vetoGate.reasons.length > 0
      ? vetoGate.reasons
      : vetoGate.reason
      ? [vetoGate.reason]
      : ["Hard risk control aborted execution routing."];

  return (
    <section
      role="alert"
      aria-label="Deterministic Veto Gate Halted"
      className="border-b border-rose-500/60 bg-rose-950/65 shadow-[inset_0_0_24px_rgba(244,63,94,0.12)]"
    >
      <div className="mx-auto flex max-w-[1600px] flex-col gap-2 px-4 py-3.5 sm:flex-row sm:items-start sm:justify-between sm:px-6">
        <div className="flex items-start gap-3">
          <AlertOctagon className="mt-0.5 h-5 w-5 shrink-0 text-rose-400" aria-hidden="true" />
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-bold tracking-wider text-rose-300">
                DETERMINISTIC VETO GATE: HALTED
              </span>
              {ruleList.map((rule) => (
                <span
                  key={rule}
                  className="tabular-mono rounded border border-rose-400/50 bg-rose-500/20 px-1.5 py-0.5 text-[10px] font-bold text-rose-200"
                >
                  {rule}
                </span>
              ))}
              {vetoGate.triggeredBy && (
                <span className="tabular-mono rounded bg-slate-900/70 px-1.5 py-0.5 text-[10px] text-rose-200/90">
                  node: {vetoGate.triggeredBy}
                </span>
              )}
            </div>
            <ul className="space-y-0.5 text-xs font-medium text-rose-100">
              {reasonList.map((r, i) => (
                <li key={i} className="flex items-start gap-1.5">
                  <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-rose-400" aria-hidden="true" />
                  <span>{r}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3 tabular-mono text-[11px] sm:justify-end">
          {(vetoGate.observedValue || vetoGate.threshold) && (
            <div className="rounded border border-rose-500/40 bg-slate-950/60 px-2.5 py-1 text-rose-200">
              <span className="text-rose-400">OBS:</span>{" "}
              <span className="font-semibold">{vetoGate.observedValue || "—"}</span>
              <span className="mx-1.5 text-slate-600">vs</span>
              <span className="text-slate-400">LIMIT:</span>{" "}
              <span className="font-semibold">{vetoGate.threshold || "—"}</span>
            </div>
          )}
          <div className="text-right leading-tight text-rose-200/80">
            <div>{times.utc}</div>
            <div className="text-[10px] text-rose-300/60">Local: {times.local}</div>
          </div>
        </div>
      </div>
    </section>
  );
}
