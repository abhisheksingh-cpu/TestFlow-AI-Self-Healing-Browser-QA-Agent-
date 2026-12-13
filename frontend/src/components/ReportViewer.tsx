"use client";

import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

/** Presents the exported run report as a readable product surface, not a raw Markdown dump. */
export default function ReportViewer({ markdown }: { markdown: string }) {
  return (
    <section className="report-shell" aria-label="Run report">
      <div className="report-heading">
        <span>TESTFLOW · RUN REPORT</span>
        <span>Execution details</span>
      </div>
      <div className="report-content">
        <ReactMarkdown remarkPlugins={[remarkGfm]} components={{
          a: ({ href, children }) => <a href={href} target="_blank" rel="noreferrer">{children}</a>,
        }}>
          {markdown}
        </ReactMarkdown>
      </div>
    </section>
  );
}
