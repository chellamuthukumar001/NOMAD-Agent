import { useState, type ReactNode } from "react";
import { CopyIcon } from "./Icons";

function renderInline(text: string): ReactNode[] {
  const parts = text.split(/(`[^`]+`|\*\*[^*]+\*\*)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("`") && part.endsWith("`")) {
      return (
        <code
          key={idx}
          className="rounded-md bg-orange-50 px-1.5 py-0.5 font-mono text-[0.85em] text-[#c2410c] ring-1 ring-orange-200/70"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    if (part.startsWith("**") && part.endsWith("**")) {
      return (
        <strong key={idx} className="font-semibold text-[#001b4e]">
          {part.slice(2, -2)}
        </strong>
      );
    }
    return part;
  });
}

function CodeBlock({ lang, code }: { lang: string; code: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="my-3 overflow-hidden rounded-xl border border-slate-200 bg-[#0b1730] shadow-sm">
      <div className="flex items-center justify-between border-b border-white/10 bg-[#001b4e] px-3 py-1.5 text-[11px] text-slate-300">
        <span className="font-mono uppercase tracking-wide">{lang || "code"}</span>
        <button
          onClick={() => {
            void navigator.clipboard.writeText(code);
            setCopied(true);
            setTimeout(() => setCopied(false), 1400);
          }}
          className="flex items-center gap-1 rounded px-1.5 py-0.5 transition hover:bg-white/10 hover:text-white"
        >
          <CopyIcon className="h-3.5 w-3.5" />
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <pre className="overflow-x-auto p-3.5 text-xs leading-relaxed text-slate-100">
        <code>{code}</code>
      </pre>
    </div>
  );
}

export function Markdown({ text }: { text: string }) {
  const segments = text.split(/```(\w*)\n([\s\S]*?)```/g);
  const blocks: ReactNode[] = [];

  for (let i = 0; i < segments.length; i++) {
    if (i % 3 === 1) {
      const lang = segments[i];
      const code = (segments[i + 1] || "").replace(/\n$/, "");
      blocks.push(<CodeBlock key={`code-${i}`} lang={lang} code={code} />);
      i += 1;
      continue;
    }
    const chunk = segments[i];
    if (!chunk.trim()) continue;
    const lines = chunk.split("\n");
    let li = 0;
    while (li < lines.length) {
      const line = lines[li];
      if (!line.trim()) {
        li++;
        continue;
      }
      if (line.trim().startsWith("|") && li + 1 < lines.length && lines[li + 1].includes("---")) {
        const header = line
          .split("|")
          .slice(1, -1)
          .map((c) => c.trim());
        li += 2;
        const rows: string[][] = [];
        while (li < lines.length && lines[li].trim().startsWith("|")) {
          rows.push(
            lines[li]
              .split("|")
              .slice(1, -1)
              .map((c) => c.trim())
          );
          li++;
        }
        blocks.push(
          <div
            key={`tbl-${i}-${li}`}
            className="my-3 overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-sm"
          >
            <table className="w-full text-xs">
              <thead className="bg-slate-50 text-[#001b4e]">
                <tr>
                  {header.map((h, hi) => (
                    <th key={hi} className="px-3 py-2 text-left font-semibold">
                      {renderInline(h)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row, ri) => (
                  <tr key={ri} className="border-t border-slate-100">
                    {row.map((cell, ci) => (
                      <td key={ci} className="px-3 py-2 text-slate-700">
                        {renderInline(cell)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        );
        continue;
      }
      const heading = line.match(/^(#{1,3})\s+(.*)$/);
      if (heading) {
        const level = heading[1].length;
        const cls =
          level === 1
            ? "mt-4 mb-2 text-lg font-bold text-[#001b4e]"
            : level === 2
              ? "mt-3.5 mb-1.5 text-[15px] font-semibold text-[#001b4e]"
              : "mt-3 mb-1 text-sm font-semibold text-orange-600";
        blocks.push(
          <div key={`h-${i}-${li}`} className={cls}>
            {renderInline(heading[2])}
          </div>
        );
        li++;
        continue;
      }
      if (/^[-*]\s+/.test(line.trim())) {
        const items: string[] = [];
        while (li < lines.length && /^[-*]\s+/.test(lines[li].trim())) {
          items.push(lines[li].trim().replace(/^[-*]\s+/, ""));
          li++;
        }
        blocks.push(
          <ul key={`ul-${i}-${li}`} className="my-2 list-disc space-y-1 pl-5 text-slate-800">
            {items.map((it, idx) => (
              <li key={idx}>{renderInline(it)}</li>
            ))}
          </ul>
        );
        continue;
      }
      blocks.push(
        <p key={`p-${i}-${li}`} className="my-1.5 leading-relaxed text-slate-800">
          {renderInline(line)}
        </p>
      );
      li++;
    }
  }

  return <div className="text-[14.5px]">{blocks}</div>;
}
