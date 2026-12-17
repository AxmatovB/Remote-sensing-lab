"use client";
// Interfeys tili: oʻzbekcha (lotin, yangi alifbo), ruscha, inglizcha. Tanlov brauzerda saqlanadi.
import { Languages } from "lucide-react";
import { LOCALES, tr, useLocale, type Locale } from "@/lib/i18n";

export function LanguageSwitcher({ compact = true }: { compact?: boolean }) {
  const locale = useLocale((s) => s.locale);
  const setLocale = useLocale((s) => s.setLocale);
  return (
    <label className="inline-flex items-center gap-1 h-7 px-1.5 rounded text-xs hover:bg-hover" title={tr("Interfeys tili")}>
      <Languages size={15} className="text-muted" />
      <select aria-label={tr("Interfeys tili")} value={locale} onChange={(e) => setLocale(e.target.value as Locale)}
        className="bg-transparent outline-none text-xs cursor-pointer">
        {LOCALES.map((l) => <option key={l.id} value={l.id} className="bg-panel text-fg">{compact ? l.short : l.label}</option>)}
      </select>
    </label>
  );
}
