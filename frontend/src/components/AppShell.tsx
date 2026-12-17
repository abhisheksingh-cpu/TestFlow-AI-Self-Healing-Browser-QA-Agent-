"use client";

import type { ReactNode } from "react";

type AppSection = "Home" | "Runs" | "Contracts" | "Evidence" | "Credentials" | "Analytics" | "Knowledge" | "Settings" | "Pull requests" | "Findings" | "Schedules";

const navigation: { label: AppSection; href: string; icon: string }[] = [
  { label: "Home", href: "/", icon: "+" },
  { label: "Runs", href: "/runs/", icon: "⌂" },
  { label: "Pull requests", href: "/pull-requests/", icon: "⑂" },
  { label: "Findings", href: "/findings/", icon: "◌" },
  { label: "Schedules", href: "/schedules/", icon: "◷" },
];

export default function AppShell({ children, active = "Home" }: { children: ReactNode; active?: AppSection }) {
  return (
    <main className="tf-momentic tf-secondary-page">
      <aside className="tf-left" aria-label="Main navigation">
        <a className="tf-brand" href="/">testflow <span>⌄</span></a>
        <a className="tf-side-link" href="/runs/"><span>⌕</span><span>Search</span><small>Ctrl+K</small></a>
        <div className="tf-team"><span>‹</span><b>Mo</b></div>
        <nav className="tf-side-nav" aria-label="Main">
          {navigation.map((item) => (
            <a key={item.label} href={item.href}
              className={active === item.label ? "tf-secondary-nav-link active" : "tf-secondary-nav-link"}
              aria-current={active === item.label ? "page" : undefined}>
              <span aria-hidden="true">{item.icon}</span><span>{item.label === "Home" ? "New session" : item.label === "Runs" ? "Sessions" : item.label}</span>
            </a>
          ))}
        </nav>
        <div className="tf-session-list tf-secondary-session-list">
          <div className="tf-session-heading">Your sessions <a href="/runs/" aria-label="View all sessions">☷</a></div>
          <a className="tf-session" href="/runs/"><span className="tf-session-title">Open session history</span><small>View previous browser runs</small></a>
        </div>
        <div className="tf-left-bottom">
          <div><b>Usage</b><a href="/settings/">Billing</a></div>
          <div className="tf-usage-line"><i /></div>
          <a className="tf-secondary-settings" href="/settings/">⚙ Settings</a>
          <a className="tf-secondary-settings" href="/settings/">ⓘ Help &amp; updates</a>
        </div>
      </aside>
      <section className="tf-center tf-secondary-center">
        <div className="tf-secondary-content">{children}</div>
      </section>
    </main>
  );
}
