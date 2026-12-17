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

export default function AppShell({
  children,
  active = "Home",
}: {
  children: ReactNode;
  active?: AppSection;
}) {
  return (
    <div className="tf-shell">
      <aside className="tf-sidebar" aria-label="Main navigation">
        <a className="tf-brand" href="/" aria-label="TestFlow home">
          <span className="tf-brand-icon" aria-hidden="true">QA</span>
          <span>TestFlow</span>
        </a>

        <nav className="tf-nav">
          {navigation.map((item) => (
            <a
              key={item.label}
              href={item.href}
              className={active === item.label ? "tf-nav-link is-active" : "tf-nav-link"}
              aria-current={active === item.label ? "page" : undefined}
            >
              <span className="tf-nav-icon" aria-hidden="true">{item.icon}</span>
              <span className="tf-nav-label">{item.label === "Home" ? "New" : item.label}</span>
              {item.soon && <span className="tf-soon">Soon</span>}
            </a>
          ))}
        </nav>

        <div className="tf-sidebar-section">
          <p className="tf-sidebar-section-title">Chats and tasks <span aria-hidden="true">⌄</span></p>
          <a href="/runs/" className="tf-recent-link"><span aria-hidden="true">○</span> Run history</a>
          <a href="/contracts/" className="tf-recent-link"><span aria-hidden="true">○</span> Verification contracts</a>
          <a href="/evidence/" className="tf-recent-link"><span aria-hidden="true">○</span> Browser evidence</a>
        </div>

        <div className="tf-sidebar-status">
          <p className="tf-connected"><span aria-hidden="true" />Gemini connected</p>
          <p>Queued-v1 · unauthenticated runs</p>
        </div>
      </aside>

      <div className="tf-workspace">
        <header className="tf-topbar">
          <p className="tf-breadcrumb">{active === "Home" ? "Workspace" : <>Workspace <span>/</span> {active}</>}</p>
          <div className="tf-topbar-actions">
            <span className="tf-search">Test workspace</span>
            <span className="tf-avatar" aria-label="Account">A</span>
          </div>
        </header>
        <div className="tf-content">{children}</div>
      </div>
    </div>
  );
}
