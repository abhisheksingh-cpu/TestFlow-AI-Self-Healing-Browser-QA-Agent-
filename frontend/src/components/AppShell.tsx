"use client";

import type { ReactNode } from "react";

type AppSection = "Home" | "Runs" | "Contracts" | "Evidence" | "Credentials" | "Analytics" | "Knowledge" | "Settings";

const navigation: { label: AppSection; href: string; icon: string; soon?: boolean }[] = [
  { label: "Home", href: "/", icon: "+" },
  { label: "Runs", href: "/runs/", icon: "⌕" },
  { label: "Contracts", href: "/contracts/", icon: "▱" },
  { label: "Evidence", href: "/evidence/", icon: "▤" },
  { label: "Analytics", href: "/analytics/", icon: "◷" },
  { label: "Knowledge", href: "/knowledge/", icon: "▧" },
  { label: "Credentials", href: "/credentials/", icon: "⌘", soon: true },
  { label: "Settings", href: "/settings/", icon: "⚙" },
];

export default function AppShell({ children, active = "Home" }: { children: ReactNode; active?: AppSection }) {
  return (
    <main className="tf-momentic tf-secondary-page">
      <aside className="tf-left" aria-label="Main navigation">
        <a className="tf-brand" href="/">testflow <span>⌄</span></a>
        <a className="tf-side-link" href="/"><span>⌕</span><span>Search</span><small>Ctrl+K</small></a>
        <div className="tf-team"><span>‹</span><b>Workspace</b></div>
        <nav className="tf-side-nav" aria-label="Workspace">
          {navigation.map((item) => (
            <a key={item.label} href={item.href}
              className={active === item.label ? "tf-secondary-nav-link active" : "tf-secondary-nav-link"}
              aria-current={active === item.label ? "page" : undefined}>
              <span aria-hidden="true">{item.icon}</span><span>{item.label === "Home" ? "New session" : item.label}</span>
              {item.soon && <small>Soon</small>}
            </a>
          ))}
        </nav>
        <div className="tf-session-list tf-secondary-session-list">
          <div className="tf-session-heading">Workspace tools</div>
          <a className="tf-session" href="/runs/"><span className="tf-session-title">Run history</span></a>
          <a className="tf-session" href="/analytics/"><span className="tf-session-title">Quality analytics</span></a>
          <a className="tf-session" href="/knowledge/"><span className="tf-session-title">Generated knowledge</span></a>
        </div>
        <div className="tf-left-bottom">
          <div><b>TestFlow</b><span>Workspace</span></div>
          <div className="tf-usage-line"><i /></div>
          <a className="tf-secondary-settings" href="/settings/">⚙ Settings</a>
        </div>
      </aside>
      <section className="tf-center tf-secondary-center">
        <div className="tf-secondary-content">{children}</div>
      </section>
    </main>
  );
}
