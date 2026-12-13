"use client";

type Props = { x: number; y: number; viewportWidth: number; viewportHeight: number; kind?: string; target?: string };

export default function FlowCursor({ x, y, viewportWidth, viewportHeight, kind = "move", target = "" }: Props) {
  const left = Math.max(0, Math.min(100, (x / Math.max(1, viewportWidth)) * 100));
  const top = Math.max(0, Math.min(100, (y / Math.max(1, viewportHeight)) * 100));
  const isClick = kind === "click";
  return (
    <div className={"flow-browser-cursor flow-browser-cursor--" + (isClick ? "click" : "move")} style={{ left: left + "%", top: top + "%" }} aria-hidden="true" title={target || "Playwright pointer position"}>
      <svg viewBox="0 0 24 32" className="flow-browser-cursor-shape">
        <path d="M2 1.5V25l6.2-6 4.1 10 4.1-1.7-4.2-9.8h8.1L2 1.5Z" fill="#fff" stroke="#080b10" strokeWidth="2" strokeLinejoin="round"/>
        <path d="M4 5.2v14.8l4-3.8 4.4 10.2 1.8-.8-4.4-10.3h6.3L4 5.2Z" fill="#f8fafc"/>
      </svg>
      {isClick && <span className="flow-browser-click-ring" />}
    </div>
  );
}
