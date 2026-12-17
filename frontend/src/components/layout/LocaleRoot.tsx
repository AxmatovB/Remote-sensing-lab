"use client";
// Til ildizi: localStorage'dagi tanlangan tilni o'qiydi va til almashganda ichidagi daraxtni qayta chizadi
// (modul darajasidagi yorliqlar va memo komponentlar ham yangi tilda ko'rinishi uchun).
// Vositalar ro'yxati serverdan tanlangan tilda qayta olinadi.
import { Fragment, useEffect, useRef } from "react";
import { useLocale } from "@/lib/i18n";
import { useApp } from "@/lib/store";
import { loadTools } from "@/components/toolbox/useTools";

export function LocaleRoot({ children }: { children: React.ReactNode }) {
  const ready = useLocale((s) => s.ready);
  const locale = useLocale((s) => s.locale);
  const first = useRef<string | null>(null);
  useEffect(() => { if (!useLocale.getState().ready) useLocale.getState().hydrate(); }, []);
  useEffect(() => {
    if (!ready) return;
    if (first.current === null) { first.current = locale; return; }
    if (useApp.getState().tools.length) loadTools(true).catch(() => {});
  }, [ready, locale]);
  if (!ready) return null;
  return <Fragment key={locale}>{children}</Fragment>;
}
