"use client";

import { useEffect, useMemo, useRef, useState } from "react";

type Command = {
  id: string;
  title: string;
  detail: string;
  keywords: string;
  section: string;
  target: string;
  focus?: boolean;
};

const COMMANDS: Command[] = [
  { id: "dashboard", title: "Go to workspace", detail: "Return to the main workspace", keywords: "home dashboard workspace overview", section: "Navigation", target: "workspace-top" },
  { id: "chat", title: "Open Flow chat", detail: "Ask Flow a QA question", keywords: "chat ask assistant conversation flow", section: "Workspace", target: "qa-chat-input", focus: true },
  { id: "website", title: "Edit website URL", detail: "Choose the website to test", keywords: "url website target address", section: "Workspace", target: "qa-website-url", focus: true },
  { id: "instructions", title: "Write test instructions", detail: "Describe the behavior to verify", keywords: "goal instructions test prompt scenario", section: "Workspace", target: "qa-test-goal", focus: true },
  { id: "plan", title: "Create a test plan", detail: "Generate a plan from your instructions", keywords: "plan steps coverage acceptance", section: "Actions", target: "create-plan-button" },
  { id: "browser", title: "View browser evidence", detail: "Jump to the latest browser screenshot", keywords: "browser screenshot live evidence stage", section: "Monitoring", target: "live-browser-stage" },
  { id: "runs", title: "Review recent runs", detail: "Inspect previous test executions", keywords: "history activity runs execution", section: "Monitoring", target: "recent-runs" },
  { id: "saved", title: "Open saved tests", detail: "Reuse or manage saved tests", keywords: "saved tests library reuse", section: "Library", target: "saved-tests-nav" },
  { id: "suites", title: "Open test suites", detail: "Group and run regression tests", keywords: "suite suites regression groups", section: "Library", target: "test-suites-nav" },
  { id: "workflows", title: "Open learned workflows", detail: "Review routines observed in Chrome", keywords: "learned workflows observer chrome routines", section: "Library", target: "learned-workflows-nav" },
];

export default function CommandPalette() {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const filtered = useMemo(() => {
    const normalized = query.trim().toLowerCase();
    if (!normalized) return COMMANDS;
    return COMMANDS.filter((item) =>
      `${item.title} ${item.detail} ${item.keywords} ${item.section}`.toLowerCase().includes(normalized),
    );
  }, [query]);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setOpen((value) => !value);
        setQuery("");
        setActiveIndex(0);
      } else if (event.key === "Escape") {
        setOpen(false);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  useEffect(() => {
    if (open) requestAnimationFrame(() => inputRef.current?.focus());
  }, [open]);

  function run(command: Command) {
    setOpen(false);
    const element = document.getElementById(command.target);
    if (!element) return;
    if (command.target === "workspace-top") {
      window.scrollTo({ top: 0, behavior: "smooth" });
      return;
    }
    if (element instanceof HTMLDetailsElement) element.open = true;
    element.scrollIntoView({ behavior: "smooth", block: "center" });
    if (command.focus) {
      window.setTimeout(() => {
        element.focus();
        if (element instanceof HTMLInputElement || element instanceof HTMLTextAreaElement) {
          element.select();
        }
      }, 220);
    } else if (command.target === "create-plan-button") {
      window.setTimeout(() => (element as HTMLButtonElement).click(), 220);
    }
  }

  function onSearchKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActiveIndex((index) => Math.min(index + 1, filtered.length - 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActiveIndex((index) => Math.max(index - 1, 0));
    } else if (event.key === "Enter" && filtered[activeIndex]) {
      event.preventDefault();
      run(filtered[activeIndex]);
    }
  }

  if (!open) {
    return <button type="button" className="command-trigger" onClick={() => { setOpen(true); setQuery(""); setActiveIndex(0); }} aria-label="Open command menu"><span>⌕</span> Search workspace <kbd>Ctrl K</kbd></button>;
  }

  let previousSection = "";
  return (
    <div className="command-overlay" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setOpen(false); }}>
      <section className="command-dialog" role="dialog" aria-modal="true" aria-label="Search workspace">
        <div className="command-search"><span>⌕</span><input ref={inputRef} value={query} onChange={(event) => { setQuery(event.target.value); setActiveIndex(0); }} onKeyDown={onSearchKeyDown} placeholder="Search pages, tools and actions…" aria-label="Search workspace" /><kbd>ESC</kbd></div>
        <p className="command-label">{query.trim() ? `RESULTS · ${filtered.length}` : "WORKSPACE SHORTCUTS"}</p>
        <div className="command-results">
          {filtered.map((item, index) => {
            const showSection = item.section !== previousSection;
            previousSection = item.section;
            return (
              <div key={item.id}>
                {showSection && <p className="command-group-label">{item.section}</p>}
                <button type="button" aria-selected={index === activeIndex} className={index === activeIndex ? "command-result-active" : ""} onMouseEnter={() => setActiveIndex(index)} onClick={() => run(item)}>
                  <span className="command-glyph">{item.section === "Actions" ? "↗" : "⌘"}</span>
                  <span><strong>{item.title}</strong><small>{item.detail}</small></span>
                  <kbd>{index === activeIndex ? "↵" : " "}</kbd>
                </button>
              </div>
            );
          })}
          {!filtered.length && <div className="command-empty"><strong>No results for “{query}”</strong><p>Try “saved tests”, “browser”, “suites”, or “create plan”.</p></div>}
        </div>
        <div className="command-footer"><span><kbd>↑</kbd> <kbd>↓</kbd> to navigate</span><span><kbd>↵</kbd> to open <kbd>esc</kbd> to close</span></div>
      </section>
    </div>
  );
}
