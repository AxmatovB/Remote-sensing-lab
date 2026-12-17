"use client";
import clsx from "clsx";
import { Handle, Position, type NodeProps } from "@xyflow/react";
import { memo } from "react";
import { statusLabel, tr, tx } from "@/lib/i18n";
import { useApp } from "@/lib/store";
import { CONNECTABLE, connectableOutputs, type StepNode as StepNodeT } from "./graph";

const STATUS_CLASS: Record<string, string> = {
  pending: "border-line",
  queued: "border-accent/60",
  waiting: "border-accent/40 border-dashed",
  running: "border-accent",
  done: "border-ok",
  failed: "border-danger",
  cancelled: "border-muted",
};

function StepNodeInner({ data, selected }: NodeProps<StepNodeT>) {
  const spec = useApp((s) => s.tools.find((t) => t.id === data.toolId));
  const inputs = (spec?.params ?? []).filter((p) => CONNECTABLE.has(p.type));
  const outputs = connectableOutputs(spec);
  const st: string = data.status ?? "pending";
  const rows = Math.max(inputs.length, outputs.length, 1);
  return (
    <div className={clsx("rounded-md border-2 bg-panel text-fg shadow-sm w-[230px]", STATUS_CLASS[st], selected && "ring-2 ring-accent/40", data.error && st === "pending" && "border-danger")}>
      <div className="px-2 py-1.5 border-b border-line">
        <div className="text-xs font-semibold truncate">{spec?.name ?? data.toolId}</div>
        <div className="flex items-center justify-between text-[10px] text-muted">
          <span className="font-mono truncate">{data.toolId}</span>
          <span className={clsx(st === "done" && "text-ok", st === "failed" && "text-danger", (st === "running" || st === "queued" || st === "waiting") && "text-accent")}>
            {st === "pending" ? "" : statusLabel(st)}{st === "running" && data.progress ? ` ${Math.round(data.progress)}%` : ""}
          </span>
        </div>
        {!spec && <div className="text-[10px] text-danger">{tr("Algoritm serverda topilmadi")}</div>}
      </div>
      <div className="relative" style={{ height: rows * 22 + 6 }}>
        {inputs.map((p, i) => (
          <div key={p.name} className="absolute left-0 text-[10px] text-muted pl-2.5" style={{ top: 3 + i * 22, lineHeight: "22px" }}>
            {p.label}{p.requires_bands?.length ? ` [${p.requires_bands.join(",")}]` : ""}
            <Handle type="target" position={Position.Left} id={p.name} style={{ top: 11, left: -5, width: 9, height: 9, background: "var(--accent)" }} />
          </div>
        ))}
        {outputs.map((o, i) => (
          <div key={o.name} className="absolute right-0 text-[10px] text-muted pr-2.5 text-right" style={{ top: 3 + i * 22, lineHeight: "22px" }}>
            {o.label || o.name}
            <Handle type="source" position={Position.Right} id={o.name} style={{ top: 11, right: -5, width: 9, height: 9, background: "var(--ok)" }} />
          </div>
        ))}
      </div>
      {data.error && <div className="px-2 py-1 text-[10px] text-danger border-t border-line break-words">{tx(data.error)}</div>}
    </div>
  );
}

export const StepNodeView = memo(StepNodeInner);
