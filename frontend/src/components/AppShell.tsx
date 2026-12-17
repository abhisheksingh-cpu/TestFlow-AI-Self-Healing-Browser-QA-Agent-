"use client";

import type { ReactNode } from "react";

type AppSection = "Home" | "Runs" | "Contracts" | "Evidence" | "Credentials" | "Settings";

const navigation: { label: AppSection; href: string; soon?: boolean }[] = [
  { label: "Home", href: "/" },
  { label: "Runs", href: "/runs" },
  { label: "Contracts", href: "/contracts" },
  { label: "Evidence", href: "/evidence" },
  { label: "Credentials", href: "/credentials", soon: true },
  { label: "Settings", href: "/settings" },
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
          <span className="tf-brand-icon" aria-hidden="true">✓</span>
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
              <span>{item.label}</span>
              {item.soon && <span className="tf-soon">Soon</span>}
            </a>
          ))}
        </nav>

        <div className="tf-sidebar-status">
          <p className="tf-connected"><span aria-hidden="true" />Gemini connected</p>
          <p>Queued-v1 · unauthenticated runs</p>
        </div>
      </aside>

      <div className="tf-workspace">
        <header className="tf-topbar">
          <p className="tf-breadcrumb">Workspace <span>/</span> {active}</p>
          <div className="tf-topbar-actions">
            <button className="tf-search" type="button" aria-label="Search (Command K)">⌘K <span>Search</span></button>
            <span className="tf-avatar" aria-label="Abhishek">AJ</span>
          </div>
        </header>
        <div className="tf-content">{children}</div>
      </div>
    </div>
  );
}
