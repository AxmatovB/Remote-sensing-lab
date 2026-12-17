"use client";
// /reference/indices: formulalar, kanallar, talqin oraliqlari, cheklovlar va asl maqolalar.
import { cmapGradient, tr } from "@/lib/i18n";
import type { RefIndex } from "./refdata";

export function IndicesReference({ indices }: { indices: RefIndex[] }) {
  return (
    <div className="grid lg:grid-cols-2 gap-4">
      {indices.map((ix) => (
        <article key={ix.key} id={`ix-${ix.key}`} className="border border-line rounded p-3 space-y-2 bg-panel scroll-mt-14 target:border-accent">
          <h3 className="text-sm font-semibold">{ix.name ?? ix.key.toUpperCase()}</h3>
          {ix.formula && <pre className="font-mono text-[12px] bg-panel-2 border border-line rounded px-2 py-1.5 whitespace-pre-wrap">{ix.formula}</pre>}
          <div className="text-xs space-y-1">
            {ix.bands && <div><span className="text-muted">{tr("Kanallar:")}</span> <span className="font-mono">{ix.bands.join(", ")}</span>{ix.range ? <span className="text-muted"> {tr("· qiymat oralig'i [")}{ix.range.join(", ")}]</span> : null}</div>}
            {ix.variables && <ul className="list-disc pl-4">{Object.entries(ix.variables).map(([k, v]) => <li key={k}><span className="font-mono">{k}</span> — {v}</li>)}</ul>}
            {ix.how && <p>{ix.how}</p>}
          </div>
          {ix.interpretation?.length ? (
            <div>
              {ix.cmap && <div className="h-2 rounded-sm border border-line mb-1" style={{ background: cmapGradient(ix.cmap) }} />}
              <table className="tbl">
                <thead><tr><th className="num">{tr("dan")}</th><th className="num">{tr("gacha")}</th><th>{tr("Talqin")}</th></tr></thead>
                <tbody>{ix.interpretation.map(([a, b, t], i) => <tr key={i}><td className="num">{a}</td><td className="num">{b}</td><td>{t}</td></tr>)}</tbody>
              </table>
            </div>
          ) : null}
          {ix.limitations && <p className="text-xs"><span className="text-muted">{tr("Cheklovlar:")}</span> {ix.limitations}</p>}
          {ix.uses?.length ? <p className="text-xs"><span className="text-muted">{tr("Qo'llanilishi:")}</span> {ix.uses.join("; ")}</p> : null}
          {ix.reference && <p className="text-[11px] text-muted">{tr("Manba:")}{" "}{ix.reference}</p>}
        </article>
      ))}
    </div>
  );
}
