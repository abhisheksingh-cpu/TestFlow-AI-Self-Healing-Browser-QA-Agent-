"use client";

type Mood = "idle" | "thinking" | "working" | "happy";

export default function CompanionMascot({ mood = "idle", size = "md" }: { mood?: Mood; size?: "sm" | "md" | "lg" }) {
  return (
    <span className={`flow-mascot flow-mascot--${size} flow-mascot--${mood}`} role="img" aria-label={mood === "thinking" ? "Flow is thinking" : mood === "working" ? "Flow is working" : mood === "happy" ? "Flow is happy" : "Flow, your QA companion"}>
      <svg viewBox="0 0 100 100" aria-hidden="true">
        <defs>
          <radialGradient id="flowPearl" cx="34%" cy="24%" r="76%">
            <stop offset="0%" stopColor="#fff" />
            <stop offset="68%" stopColor="#f1f2f5" />
            <stop offset="100%" stopColor="#c8cbd3" />
          </radialGradient>
          <filter id="flowShadow" x="-30%" y="-30%" width="160%" height="180%">
            <feGaussianBlur stdDeviation="3" />
          </filter>
        </defs>
        <ellipse className="flow-mascot-shadow" cx="50" cy="88" rx="27" ry="5" fill="#000" opacity=".2" filter="url(#flowShadow)" />
        <path d="M50 8C26 8 8 26 8 52c0 25 17 39 42 39s42-14 42-39C92 26 74 8 50 8Z" fill="url(#flowPearl)" />
        <path d="M18 37C24 19 38 13 51 13" fill="none" stroke="#fff" strokeWidth="3" strokeLinecap="round" opacity=".72" />
        <ellipse className="flow-mascot-eye flow-mascot-eye--left" cx="39" cy="46" rx="7.2" ry="13" transform="rotate(-27 39 46)" fill="#101114" />
        <ellipse className="flow-mascot-eye flow-mascot-eye--right" cx="67" cy="36" rx="6.2" ry="11.5" transform="rotate(-27 67 36)" fill="#101114" />
      </svg>
      <span className="flow-mascot-spark" aria-hidden="true">✦</span>
    </span>
  );
}
