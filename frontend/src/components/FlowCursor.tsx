"use client";

export default function FlowCursor() {
  return (
    <div className="flow-browser-cursor" aria-hidden="true">
      <svg viewBox="0 0 48 52" className="flow-browser-cursor-shape">
        <path
          d="M7 5 C19 10 25 19 28 31 L36 23 L41 45 L19 38 L26 33 C22 22 16 13 7 5Z"
          fill="#f5f7fb"
          stroke="#111722"
          strokeWidth="2.2"
          strokeLinejoin="round"
          strokeLinecap="round"
        />
        <path d="M9 7 C19 13 23 20 26 29" fill="none" stroke="#9eafff" strokeWidth="2" strokeLinecap="round" />
        <circle cx="8" cy="6" r="3" fill="#9eafff" />
      </svg>
      <span className="flow-browser-cursor-label">FLOW</span>
    </div>
  );
}
