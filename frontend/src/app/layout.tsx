import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";
import "./readability.css";
import "./reference-layout.css";

export const metadata: Metadata = {
  title: "TestFlow — Your AI QA Teammate",
  description: "Talk to your AI QA teammate. Describe a user journey and watch TestFlow explore, verify, and report with browser evidence.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
        <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet" />
      </head>
      <body>{children}</body>
    </html>
  );
}
