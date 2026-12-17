"use client";
import clsx from "clsx";
import { ChevronDown, ChevronRight } from "lucide-react";
import { useState, type ReactNode } from "react";

/** Yig'iladigan bo'lim (progressive disclosure). */
export function Collapsible({ title, defaultOpen = false, children, right, className, tone }: {
  title: ReactNode; defaultOpen?: boolean; children: ReactNode; right?: ReactNode; className?: string; tone?: "edu";
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className={clsx("border border-line rounded", tone === "edu" && "border-dashed bg-panel-2", className)}>
      <div className="flex items-center">
        <button type="button" onClick={() => setOpen(!open)} className="flex-1 flex items-center gap-1 px-2 py-1.5 text-xs font-medium text-left hover:bg-hover rounded">
          {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
          {title}
        </button>
        {right && <div className="pr-1">{right}</div>}
      </div>
      {open && <div className="px-2 pb-2 pt-1">{children}</div>}
    </div>
  );
}

export function PanelHeader({ title, children }: { title: ReactNode; children?: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-2 h-8 px-2 border-b border-line shrink-0">
      <div className="text-xs font-semibold uppercase tracking-wide text-muted truncate">{title}</div>
      <div className="flex items-center gap-0.5">{children}</div>
    </div>
  );
}

export function KV({ rows }: { rows: [ReactNode, ReactNode][] }) {
  return (
    <table className="tbl">
      <tbody>
        {rows.map(([k, v], i) => (
          <tr key={i}>
            <th className="w-[42%] !bg-transparent font-normal">{k}</th>
            <td className="break-all">{v ?? "—"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
