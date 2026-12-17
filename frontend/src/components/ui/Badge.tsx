"use client";
import { tr } from "@/lib/i18n";
import clsx from "clsx";
import type { ReactNode } from "react";

export function Badge({ tone = "neutral", children, title }: { tone?: "neutral" | "ok" | "warn" | "danger" | "accent"; children: ReactNode; title?: string }) {
  return (
    <span
      title={title}
      className={clsx(
        "inline-flex items-center rounded px-1.5 h-[18px] text-[10px] font-semibold tracking-wide uppercase border whitespace-nowrap",
        tone === "neutral" && "border-line text-muted",
        tone === "ok" && "border-ok/60 text-ok",
        tone === "warn" && "border-warn/60 text-warn",
        tone === "danger" && "border-danger/60 text-danger",
        tone === "accent" && "border-accent/60 text-accent",
      )}
    >
      {children}
    </span>
  );
}

/** REAL / DEMO belgisi (provenance). Ma'lumot yo'q bo'lsa hech narsa ko'rsatmaydi. */
export function ProvenanceBadge({ provenance }: { provenance?: { real?: boolean; demo?: boolean; provider?: string } | null }) {
  if (!provenance) return null;
  return (
    <span className="inline-flex gap-1">
      {provenance.demo && <Badge tone="warn" title={tr("Namuna (demo) ma'lumot — haqiqiy kuzatuv emas")}>DEMO</Badge>}
      {provenance.real && !provenance.demo && (
        <Badge tone="ok" title={tr("Haqiqiy sun'iy yo'ldosh ma'lumotidan hisoblangan{0}", [provenance.provider ? ` (${provenance.provider})` : ""])}>REAL</Badge>
      )}
      {!provenance.real && !provenance.demo && <Badge tone="neutral" title={tr("Yuklangan fayl yoki manbasi noma'lum")}>FAYL</Badge>}
    </span>
  );
}
