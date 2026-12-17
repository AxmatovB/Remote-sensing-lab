"use client";
import { tr } from "@/lib/i18n";
import clsx from "clsx";
import { AlertTriangle, Loader2, WifiOff } from "lucide-react";
import type { ReactNode } from "react";
import { useApp } from "@/lib/store";

export function Spinner({ size = 14 }: { size?: number }) {
  return <Loader2 size={size} className="animate-spin text-muted" />;
}

export function ErrorText({ children }: { children: ReactNode }) {
  if (!children) return null;
  return (
    <div className="flex gap-1.5 items-start text-xs text-danger border border-danger/40 bg-danger/5 rounded px-2 py-1.5 whitespace-pre-wrap break-words">
      <AlertTriangle size={14} className="shrink-0 mt-px" />
      <div className="min-w-0">{children}</div>
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="text-xs text-muted px-2 py-4 text-center">{children}</div>;
}

/** Backend ishlamayotganini ko'rsatuvchi ogohlantirish (faqat aloqa yo'q bo'lsa). */
export function OfflineNotice({ className }: { className?: string }) {
  const online = useApp((s) => s.backendOnline);
  if (online !== false) return null;
  return (
    <div className={clsx("flex items-center gap-1.5 text-xs text-warn border border-warn/40 rounded px-2 py-1.5", className)}>
      <WifiOff size={14} /> {tr("Backend bilan aloqa yo'q — server ishga tushirilganini tekshiring.")}
    </div>
  );
}

export function ProgressBar({ value, status }: { value: number; status?: string }) {
  const v = Math.max(0, Math.min(100, value || 0));
  return (
    <div className="h-1.5 w-full rounded bg-panel-2 border border-line overflow-hidden">
      <div
        className={clsx("h-full transition-[width] duration-300",
          status === "failed" ? "bg-danger" : status === "cancelled" ? "bg-muted" : status === "done" ? "bg-ok" : "bg-accent")}
        style={{ width: `${status === "done" ? 100 : v}%` }}
      />
    </div>
  );
}
