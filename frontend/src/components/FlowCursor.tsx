"use client";

type Props = { action?: string; target?: string };

export default function FlowCursor({ action = "", target = "" }: Props) {
  const normalized = action.toLowerCase();
  const isClick = normalized.includes("click") || normalized.includes("press");
  const isType = normalized.includes("type") || normalized.includes("fill") || normalized.includes("input");
  const kind = isClick ? "click" : isType ? "type" : "move";
  return (
    <div className={`flow-browser-cursor flow-browser-cursor--${kind}`} aria-hidden="true" title={target || action || "Flow is navigating"}>
      <svg viewBox="0 0 24 32" className="flow-browser-cursor-shape">
        <path d="M2 1.5V25l6.2-6 4.1 10 4.1-1.7-4.2-9.8h8.1L2 1.5Z" fill="#fff" stroke="#080b10" strokeWidth="2" strokeLinejoin="round"/>
        <path d="M4 5.2v14.8l4-3.8 4.4 10.2 1.8-.8-4.4-10.3h6.3L4 5.2Z" fill="#f8fafc"/>
      </svg>
      {isClick && <span className="flow-browser-click-ring" />}
      <span className="flow-browser-cursor-caption">{isClick ? "clicking" : isType ? "typing" : "navigating"}</span>
    </div>
  );
}
