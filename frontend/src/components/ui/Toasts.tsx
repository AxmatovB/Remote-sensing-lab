"use client";
import clsx from "clsx";
import { X } from "lucide-react";
import { useApp } from "@/lib/store";
import { tr, tx } from "@/lib/i18n";

export function Toasts() {
  const toasts = useApp((s) => s.toasts);
  const dismiss = useApp((s) => s.dismissToast);
  return (
    <div className="fixed bottom-8 right-3 z-[60] flex flex-col gap-1.5 w-80">
      {toasts.map((t) => (
        <div key={t.id} className={clsx("flex items-start gap-2 text-xs rounded border px-2.5 py-2 bg-panel shadow",
          t.kind === "error" ? "border-danger/60" : t.kind === "success" ? "border-ok/60" : "border-line")}>
          <span className={clsx("mt-0.5 h-2 w-2 rounded-full shrink-0", t.kind === "error" ? "bg-danger" : t.kind === "success" ? "bg-ok" : "bg-accent")} />
          <div className="flex-1 break-words">{tx(t.text)}</div>
          <button type="button" aria-label={tr("Yopish")} onClick={() => dismiss(t.id)} className="text-muted hover:text-fg"><X size={12} /></button>
        </div>
      ))}
    </div>
  );
}
