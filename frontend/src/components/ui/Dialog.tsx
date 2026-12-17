"use client";
import { tr } from "@/lib/i18n";
import { X } from "lucide-react";
import { useEffect, useId, useRef, type ReactNode } from "react";
import { IconBtn } from "./Button";

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** Modal oyna: Esc yopadi, ochilganda fokus oynaga o'tadi, Tab oyna ichida aylanadi, yopilganda fokus qaytadi. */
export function Dialog({ title, onClose, children, width = 440 }: { title: string; onClose: () => void; children: ReactNode; width?: number }) {
  const box = useRef<HTMLDivElement>(null);
  const titleId = useId();
  // onClose ko'pincha har renderda yangi funksiya — effekt faqat ochilishda bir marta ishlashi uchun ref orqali
  const closeRef = useRef(onClose);
  useEffect(() => { closeRef.current = onClose; }, [onClose]);
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    const first = box.current?.querySelector<HTMLElement>(FOCUSABLE);
    (first ?? box.current)?.focus();
    const h = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.stopPropagation(); closeRef.current(); return; }
      if (e.key !== "Tab" || !box.current) return;
      const els = Array.from(box.current.querySelectorAll<HTMLElement>(FOCUSABLE)).filter((el) => el.offsetParent !== null);
      if (!els.length) return;
      const a = els[0], z = els[els.length - 1];
      if (e.shiftKey && document.activeElement === a) { e.preventDefault(); z.focus(); }
      else if (!e.shiftKey && document.activeElement === z) { e.preventDefault(); a.focus(); }
    };
    window.addEventListener("keydown", h);
    return () => { window.removeEventListener("keydown", h); prev?.focus?.(); };
  }, []);
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center pt-24 bg-black/30" onMouseDown={onClose}>
      <div ref={box} tabIndex={-1} className="bg-panel border border-line rounded shadow-lg max-h-[75vh] flex flex-col outline-none" style={{ width }}
        onMouseDown={(e) => e.stopPropagation()} role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <div className="flex items-center justify-between px-3 h-9 border-b border-line">
          <div id={titleId} className="text-sm font-semibold">{title}</div>
          <IconBtn title={tr("Yopish (Esc)")} onClick={onClose}><X size={14} /></IconBtn>
        </div>
        <div className="p-3 overflow-auto thin-scroll">{children}</div>
      </div>
    </div>
  );
}
