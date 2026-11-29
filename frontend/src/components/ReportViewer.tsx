"use client";

import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

/** Renders the Markdown bug report the API generates (headings, lists, tables). */
export default function ReportViewer({ markdown }: { markdown: string }) {
  return (
    <div className="report overflow-x-auto rounded-lg border border-gray-200 bg-gray-50 p-4 text-sm">
      <ReactMarkdown remarkPlugins={[remarkGfm]}>{markdown}</ReactMarkdown>
    </div>
  );
}
