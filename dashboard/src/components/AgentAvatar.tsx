import type { AgentStatus } from "../types/trading";

export type AvatarMood = "calm" | "happy" | "skeptical" | "alarmed";

export interface AgentPalette {
  ring: string;
  glow: string;
  badgeBg: string;
  accent: string;
  line: string;
  label: string;
}

export const AGENT_PALETTES: Record<string, AgentPalette> = {
  market_scanner: {
    ring: "#38bdf8",
    glow: "rgba(56, 189, 248, 0.35)",
    badgeBg: "bg-sky-500/15 border-sky-400/50 text-sky-200",
    accent: "#7dd3fc",
    line: "#38bdf8",
    label: "SCAN",
  },
  liquidity: {
    ring: "#a78bfa",
    glow: "rgba(167, 139, 250, 0.35)",
    badgeBg: "bg-violet-500/15 border-violet-400/50 text-violet-200",
    accent: "#c4b5fd",
    line: "#a78bfa",
    label: "LIQ",
  },
  technical: {
    ring: "#2dd4bf",
    glow: "rgba(45, 212, 191, 0.35)",
    badgeBg: "bg-teal-500/15 border-teal-400/50 text-teal-200",
    accent: "#5eead4",
    line: "#2dd4bf",
    label: "TECH",
  },
  sentiment: {
    ring: "#fb923c",
    glow: "rgba(251, 146, 60, 0.35)",
    badgeBg: "bg-orange-500/15 border-orange-400/50 text-orange-200",
    accent: "#fdba74",
    line: "#fb923c",
    label: "SENT",
  },
  risk: {
    ring: "#60a5fa",
    glow: "rgba(96, 165, 250, 0.35)",
    badgeBg: "bg-blue-500/15 border-blue-400/50 text-blue-200",
    accent: "#93c5fd",
    line: "#60a5fa",
    label: "RISK",
  },
  execution: {
    ring: "#10b981",
    glow: "rgba(16, 185, 129, 0.4)",
    badgeBg: "bg-emerald-500/15 border-emerald-400/50 text-emerald-200",
    accent: "#6ee7b7",
    line: "#10b981",
    label: "EXEC",
  },
};

export function resolveAvatarMood(
  status: AgentStatus,
  vetoStatus: "OPEN" | "VETOED" | "COOLDOWN" = "OPEN"
): AvatarMood {
  if (status === "VETOED" || status === "ERROR") return "alarmed";
  if (status === "ANALYZING" || status === "STALE") return "skeptical";
  if (vetoStatus === "COOLDOWN" && (status === "APPROVED" || status === "IDLE")) {
    return "skeptical";
  }
  if (status === "APPROVED" || status === "SIGNAL_LONG") return "happy";
  if (status === "SIGNAL_SHORT") return "skeptical";
  return "calm";
}

export function resolveEffectiveRing(
  agentId: string,
  status: AgentStatus,
  vetoStatus: "OPEN" | "VETOED" | "COOLDOWN" = "OPEN"
): { ring: string; glow: string } {
  const base = AGENT_PALETTES[agentId] ?? AGENT_PALETTES.market_scanner!;
  if (status === "VETOED" || status === "ERROR") {
    return { ring: "#f43f5e", glow: "rgba(244, 63, 94, 0.55)" };
  }
  if (agentId === "execution") {
    if (vetoStatus === "VETOED") {
      return { ring: "#f43f5e", glow: "rgba(244, 63, 94, 0.55)" };
    }
    if (vetoStatus === "COOLDOWN") {
      return { ring: "#f59e0b", glow: "rgba(245, 158, 11, 0.45)" };
    }
    return { ring: "#10b981", glow: "rgba(16, 185, 129, 0.48)" };
  }
  if (status === "ANALYZING" || status === "STALE") {
    return { ring: "#f59e0b", glow: "rgba(245, 158, 11, 0.38)" };
  }
  return { ring: base.ring, glow: base.glow };
}

interface AgentAvatarProps {
  agentId: string;
  status: AgentStatus;
  vetoStatus?: "OPEN" | "VETOED" | "COOLDOWN";
  size?: "sm" | "md" | "lg";
  selected?: boolean;
  calmMode?: boolean;
  className?: string;
}

const SIZE_PX: Record<NonNullable<AgentAvatarProps["size"]>, number> = {
  sm: 32,
  md: 40,
  lg: 46,
};

function renderAccessory(agentId: string, accent: string) {
  switch (agentId) {
    case "market_scanner":
      // Radar antenna dot
      return (
        <g>
          <line x1="24" y1="6" x2="24" y2="11" stroke={accent} strokeWidth="2" strokeLinecap="round" />
          <circle cx="24" cy="4.5" r="2.2" fill={accent} />
        </g>
      );
    case "liquidity":
      // Twin droplet/wave crest
      return (
        <path
          d="M18 10 Q24 4.5 30 10"
          fill="none"
          stroke={accent}
          strokeWidth="2"
          strokeLinecap="round"
        />
      );
    case "technical":
      // Sleek chevron brow visor
      return (
        <path
          d="M17 15 L24 12.2 L31 15"
          fill="none"
          stroke={accent}
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      );
    case "sentiment":
      // Signal side ear-nodes
      return (
        <g>
          <rect x="4.5" y="21" width="3.5" height="7" rx="1.7" fill={accent} />
          <rect x="40" y="21" width="3.5" height="7" rx="1.7" fill={accent} />
        </g>
      );
    case "risk":
      // Small crown shield mark
      return (
        <path
          d="M24 10.5 L27.5 12 L26.8 15.8 L24 17.3 L21.2 15.8 L20.5 12 Z"
          fill={accent}
          fillOpacity="0.85"
        />
      );
    case "execution":
      // Crisp spark bolt mark
      return (
        <path
          d="M25 6.5 L21 12.5 L24.2 12.5 L23 16.5 L27.2 10.5 L24 10.5 Z"
          fill={accent}
        />
      );
    default:
      return null;
  }
}

export function AgentAvatar({
  agentId,
  status,
  vetoStatus = "OPEN",
  size = "md",
  selected = false,
  calmMode = false,
  className = "",
}: AgentAvatarProps) {
  const palette = AGENT_PALETTES[agentId] ?? AGENT_PALETTES.market_scanner!;
  const { ring, glow } = resolveEffectiveRing(agentId, status, vetoStatus);
  const mood = resolveAvatarMood(status, vetoStatus);
  const px = SIZE_PX[size];

  const motionClass = calmMode
    ? ""
    : mood === "alarmed"
    ? "anim-shake"
    : mood === "happy"
    ? "anim-bounce"
    : "anim-bob";

  const faceBg =
    mood === "alarmed"
      ? "#2a0e19"
      : mood === "happy"
      ? "#0d2420"
      : mood === "skeptical"
      ? "#261d0e"
      : "#111b2e";

  const eyeFill =
    mood === "alarmed"
      ? "#fda4af"
      : mood === "happy"
      ? "#a7f3d0"
      : mood === "skeptical"
      ? "#fcd34d"
      : "#e2e8f0";

  return (
    <div
      className={`relative inline-flex shrink-0 items-center justify-center ${motionClass} ${className}`}
      style={{
        width: px,
        height: px,
        filter: selected ? `drop-shadow(0 0 10px ${ring})` : `drop-shadow(0 0 6px ${glow})`,
      }}
      aria-hidden="true"
    >
      <svg
        width={px}
        height={px}
        viewBox="0 0 48 48"
        className="overflow-visible"
      >
        {/* Outer aura pulse when selected, happy, or alarmed */}
        {(selected || mood === "alarmed" || mood === "happy") && (
          <circle
            cx="24"
            cy="25"
            r={selected ? 21.5 : 20}
            fill="none"
            stroke={ring}
            strokeWidth={selected ? "2.4" : "1.5"}
            strokeOpacity={selected ? "0.9" : "0.5"}
            className={!calmMode && (selected || mood === "alarmed") ? "anim-halo" : ""}
          />
        )}

        {/* Base circular chassis & ring */}
        <circle
          cx="24"
          cy="25"
          r="17"
          fill={faceBg}
          stroke={ring}
          strokeWidth={selected ? "3" : "2.4"}
        />

        {/* Subtle inner glass highlight */}
        <path
          d="M12.5 21 A12.5 12.5 0 0 1 35.5 21"
          fill="none"
          stroke="rgba(255,255,255,0.12)"
          strokeWidth="2"
          strokeLinecap="round"
        />

        {/* Unique role accessory */}
        {renderAccessory(agentId, mood === "alarmed" ? "#fb7185" : palette.accent)}

        {/* Dynamic Facial Expressions */}
        {mood === "happy" && (
          <g>
            {/* Happy cheeks */}
            <circle cx="14.5" cy="28.5" r="2.1" fill="#34d399" fillOpacity="0.3" />
            <circle cx="33.5" cy="28.5" r="2.1" fill="#34d399" fillOpacity="0.3" />
            {/* Bright smiling arch eyes */}
            <path d="M15.5 25 Q18 21.5 20.5 25" fill="none" stroke={eyeFill} strokeWidth="2.3" strokeLinecap="round" />
            <path d="M27.5 25 Q30 21.5 32.5 25" fill="none" stroke={eyeFill} strokeWidth="2.3" strokeLinecap="round" />
            {/* Confident smile */}
            <path d="M18.5 30.2 Q24 35.5 29.5 30.2" fill="none" stroke={eyeFill} strokeWidth="2.2" strokeLinecap="round" />
          </g>
        )}

        {mood === "alarmed" && (
          <g>
            {/* Angled alert brows */}
            <line x1="14.5" y1="20.5" x2="20.5" y2="22.8" stroke="#fb7185" strokeWidth="2.2" strokeLinecap="round" />
            <line x1="33.5" y1="20.5" x2="27.5" y2="22.8" stroke="#fb7185" strokeWidth="2.2" strokeLinecap="round" />
            {/* Wide alarmed eyes */}
            <circle cx="18" cy="25.8" r="2.4" fill={eyeFill} />
            <circle cx="30" cy="25.8" r="2.4" fill={eyeFill} />
            {/* Frowning mouth */}
            <path d="M18.5 34 Q24 29.2 29.5 34" fill="none" stroke="#fb7185" strokeWidth="2.2" strokeLinecap="round" />
          </g>
        )}

        {mood === "skeptical" && (
          <g>
            {/* Asymmetric brow */}
            <line x1="15" y1="21.5" x2="20.5" y2="22.5" stroke="#fbbf24" strokeWidth="2" strokeLinecap="round" />
            <line x1="27.5" y1="22.8" x2="33" y2="20.5" stroke="#fbbf24" strokeWidth="2" strokeLinecap="round" />
            {/* Squinting sideways eyes */}
            <rect x="15.8" y="24.5" width="4.8" height="2.6" rx="1.3" fill={eyeFill} />
            <rect x="27.4" y="24.5" width="4.8" height="2.6" rx="1.3" fill={eyeFill} />
            {/* Tilted skeptical line mouth */}
            <path d="M19 32 L29 30.2" fill="none" stroke={eyeFill} strokeWidth="2.1" strokeLinecap="round" />
          </g>
        )}

        {mood === "calm" && (
          <g>
            {/* Calm blinking eyes */}
            <circle cx="18" cy="24.8" r="2.1" fill={eyeFill} className={calmMode ? "" : "anim-blink"} />
            <circle cx="30" cy="24.8" r="2.1" fill={eyeFill} className={calmMode ? "" : "anim-blink"} />
            {/* Gentle neutral smile */}
            <path d="M19.5 31.2 Q24 33.4 28.5 31.2" fill="none" stroke={eyeFill} strokeWidth="1.9" strokeLinecap="round" />
          </g>
        )}
      </svg>
    </div>
  );
}
