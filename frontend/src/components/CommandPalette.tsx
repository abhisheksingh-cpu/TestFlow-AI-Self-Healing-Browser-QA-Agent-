"use client";

import { useEffect, useMemo, useState } from "react";

const COMMANDS = [
  { title: "Ask Flow a question", detail: "Jump to the conversation", target: "qa-chat-input", keywords: "chat ask conversation" },
  { title: "Set the website URL", detail: "Focus the test target", target: "qa-website-url", keywords: "url website target" },
  { title: "Write test instructions", detail: "Describe what should happen", target: "qa-test-goal", keywords: "goal instructions test" },
  { title: "Create a test plan", detail: "Generate a plan from your instructions", target: "create-plan-button", keywords: "plan steps coverage" },
  { title: "Watch the live browser", detail: "Jump to browser evidence", target: "live-browser-stage", keywords: "browser screenshot live evidence" },
  { title: "Review recent runs", detail: "Jump to execution history", target: "recent-runs", keywords: "history activity runs" },
];

export default function CommandPalette() {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const filtered = useMemo(() => COMMANDS.filter((item) => `${item.title} ${item.detail} ${item.keywords}`.toLowerCase().includes(query.toLowerCase())), [query]);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault(); setOpen((value) => !value); setQuery("");
      } else if (event.key === "Escape") setOpen(false);
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  function run(target: string) {
    setOpen(false);
    if (target === "live-browser-stage" || target === "recent-runs") {
      document.getElementById(target)?.scrollIntoView({ behavior: "smooth", block: "center" });
      return;
    }
    const element = document.getElementById(target) as HTMLElement | null;
    element?.focus();
    if (target === "create-plan-button") element?.click();
  }

  if (!open) return <button type="button" className="command-trigger" onClick={() => setOpen(true)} aria-label="Open command menu"><span>⌕</span> Quick actions <kbd>Ctrl K</kbd></button>;

  return (
    <div className="command-overlay" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setOpen(false); }}>
      <section className="command-dialog" role="dialog" aria-modal="true" aria-label="Quick actions">
        <div className="command-search"><span>⌕</span><input autoFocus value={query} onChange={(event) => setQuery(event.target.value)} placeholder="What would you like to do?" aria-label="Search commands" /><kbd>ESC</kbd></div>
        <p className="command-label">QUICK ACTIONS</p>
        <div className="command-results">
          {filtered.map((item) => <button type="button" key={item.target} onClick={() => run(item.target)}><span className="command-glyph">↗</span><span><strong>{item.title}</strong><small>{item.detail}</small></span><kbd>↵</kbd></button>)}
          {!filtered.length && <p className="command-empty">No matching actions. Try “browser”, “plan” or “test”.</p>}
        </div>
      </section>
    </div>
  );
}
