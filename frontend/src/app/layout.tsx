import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";
import "./theme-cinematic.css";

export const metadata: Metadata = {
  title: "TestFlow — Your AI QA Teammate",
  description: "Talk to your AI QA teammate. Describe a user journey and watch TestFlow explore, verify, and report with browser evidence.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
