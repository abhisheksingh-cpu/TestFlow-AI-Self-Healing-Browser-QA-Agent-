"use client";

type Mood = "idle" | "thinking" | "working" | "happy";

export default function CompanionMascot({ mood = "idle", size = "md" }: { mood?: Mood; size?: "sm" | "md" | "lg" }) {
  const label = mood === "thinking" ? "Flow is thinking" : mood === "working" ? "Flow is working" : mood === "happy" ? "Flow is happy" : "Flow, your QA companion";
  return (
    <span className={`flow-mascot flow-mascot--${size} flow-mascot--${mood}`} role="img" aria-label={label}>
      <span className="flow-mascot-shadow" aria-hidden="true" />
      <span className="flow-mascot-body" aria-hidden="true">
        <span className="flow-mascot-gloss" />
        <span className="flow-mascot-eye flow-mascot-eye--left" />
        <span className="flow-mascot-eye flow-mascot-eye--right" />
        <span className="flow-mascot-mouth" />
        <span className="flow-mascot-arm flow-mascot-arm--left" />
        <span className="flow-mascot-arm flow-mascot-arm--right" />
      </span>
      <span className="flow-mascot-spark" aria-hidden="true">✦</span>
    </span>
  );
}
