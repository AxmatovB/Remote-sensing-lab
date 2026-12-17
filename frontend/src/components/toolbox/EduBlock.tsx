"use client";
// "O'rganish" bloki: algoritm haqida ta'limiy matn. Real natijalardan aniq ajratilgan (shtrixli chegara).
import { GraduationCap } from "lucide-react";
import { Collapsible } from "@/components/ui/Section";
import { EDU_LABEL, tr } from "@/lib/i18n";
import type { ToolSpec } from "@/lib/types";

export function EduBlock({ edu }: { edu: ToolSpec["edu"] }) {
  const keys = (["what", "why", "inputs", "formula", "interpretation", "limitations"] as const).filter((k) => edu?.[k]);
  if (!keys.length && !edu?.references?.length) return null;
  return (
    <Collapsible tone="edu" title={<span className="inline-flex items-center gap-1.5"><GraduationCap size={13} /> {tr("O'rganish (nazariya)")}</span>}>
      <div className="space-y-2 text-xs">
        {keys.map((k) => (
          <div key={k}>
            <div className="font-semibold text-muted text-[11px] uppercase tracking-wide">{EDU_LABEL[k]}</div>
            {k === "formula" ? (
              <pre className="font-mono text-[12px] bg-panel border border-line rounded px-2 py-1.5 whitespace-pre-wrap">{edu[k]}</pre>
            ) : (
              <p className="whitespace-pre-wrap">{edu[k]}</p>
            )}
          </div>
        ))}
        {edu?.references && edu.references.length > 0 && (
          <div>
            <div className="font-semibold text-muted text-[11px] uppercase tracking-wide">{EDU_LABEL.references}</div>
            <ul className="list-disc pl-4 space-y-0.5">
              {edu.references.map((r, i) => (
                <li key={i}>{/^https?:\/\//.test(r) ? <a className="text-accent hover:underline break-all" href={r} target="_blank" rel="noreferrer">{r}</a> : r}</li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </Collapsible>
  );
}
