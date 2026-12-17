"use client";
// Job hisobotini (result.report) umumiy ko'rinishda chizadi: statistika, gistogrammalar, jadvallar,
// confusion matrix (OA/PA/UA/Kappa), indeks uchun piksel bo'yicha hisoblash qadamlari.
// Faqat backend qaytargan haqiqiy qiymatlar ko'rsatiladi.
import { Download } from "lucide-react";
import { createContext, useContext, type ReactNode } from "react";
import { HistogramChart } from "@/components/ui/Chart";
import { downloadCsv, safeName } from "@/components/ui/download";
import { Collapsible } from "@/components/ui/Section";
import { num } from "@/lib/format";
import { reportLabel, STAT_LABEL, tr } from "@/lib/i18n";

type Obj = Record<string, unknown>;
const isObj = (v: unknown): v is Obj => !!v && typeof v === "object" && !Array.isArray(v);
const isHist = (v: unknown): v is { counts: number[]; edges: number[] } =>
  isObj(v) && Array.isArray(v.counts) && Array.isArray(v.edges) && (v.edges as unknown[]).length === (v.counts as unknown[]).length + 1;
const isConfusion = (v: unknown): v is Obj => isObj(v) && Array.isArray(v.matrix) && ("overall_accuracy" in v || "kappa" in v);
const isTrace = (v: unknown): v is { steps: string[]; value?: number; index?: string; inputs?: Obj } => isObj(v) && Array.isArray(v.steps) && (v.steps as unknown[]).every((x) => typeof x === "string");
const isRows = (v: unknown): v is Obj[] => Array.isArray(v) && v.length > 0 && v.every(isObj);
const isStats = (v: unknown): v is Obj => isObj(v) && ("mean" in v || "count" in v) && ("min" in v || "count" in v);
const isNumMatrix = (v: unknown): v is number[][] => Array.isArray(v) && v.length > 0 && v.every((r) => Array.isArray(r) && r.every((x) => typeof x === "number" || x === null));

const label = reportLabel;

/** Yuklab olinadigan fayl nomi prefiksi (masalan "stats.class_area_ab12cd34"). */
const FileBase = createContext("hisobot");

/** Jadvalni CSV sifatida yuklab olish tugmasi — faqat hisobotdagi qiymatlar yoziladi. */
function CsvBtn({ name, rows }: { name: string; rows: () => unknown[][] }) {
  const base = useContext(FileBase);
  return (
    <button type="button" title={tr("\"{0}\" jadvalini CSV sifatida yuklab olish", [label(name)])} aria-label={tr("{0} — CSV yuklab olish", [label(name)])}
      onClick={() => downloadCsv(`${safeName(base)}_${safeName(name)}.csv`, rows())}
      className="inline-flex items-center gap-1 h-5 px-1.5 rounded border border-line text-[10px] text-muted hover:text-fg hover:bg-hover">
      <Download size={10} /> CSV
    </button>
  );
}

function fmt(v: unknown): ReactNode {
  if (v === null || v === undefined) return "—";
  if (typeof v === "number") return num(v, 4);
  if (typeof v === "boolean") return v ? "ha" : tr("yo'q");
  if (typeof v === "string") return /^#[0-9a-f]{6}$/i.test(v) ? <span className="inline-flex items-center gap-1"><span className="h-3 w-3 rounded-sm inline-block border border-line" style={{ background: v }} />{v}</span> : v;
  if (Array.isArray(v) && v.every((x) => typeof x !== "object")) return v.map((x) => (typeof x === "number" ? num(x, 4) : String(x))).join(", ");
  return <code className="text-[11px] break-all">{JSON.stringify(v)}</code>;
}

function RowsTable({ rows, name }: { rows: Obj[]; name: string }) {
  const cols = Array.from(new Set(rows.flatMap((r) => Object.keys(r))));
  return (
    <div className="space-y-1">
    <div className="flex justify-end"><CsvBtn name={name} rows={() => [cols, ...rows.map((r) => cols.map((c) => r[c]))]} /></div>
    <div className="overflow-auto thin-scroll max-h-72">
      <table className="tbl">
        <thead><tr>{cols.map((c) => <th key={c} className={typeof rows[0][c] === "number" ? "num" : ""}>{label(c)}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i}>{cols.map((c) => <td key={c} className={typeof r[c] === "number" ? "num" : ""}>{fmt(r[c])}</td>)}</tr>)}</tbody>
      </table>
    </div>
    </div>
  );
}

function confusionRows(v: Obj): unknown[][] {
  const m = v.matrix as number[][];
  const names = (Array.isArray(v.names) ? v.names : Array.isArray(v.labels) ? v.labels : m.map((_, i) => i + 1)).map(String);
  const pa = (v.producers_accuracy ?? {}) as Obj;
  const ua = (v.users_accuracy ?? {}) as Obj;
  return [
    [tr("reference \\ predicted"), ...names, "producers_accuracy"],
    ...m.map((row, i) => [names[i], ...row, pa[names[i]] ?? ""]),
    ["users_accuracy", ...names.map((n) => ua[n] ?? ""), ""],
    [],
    ["overall_accuracy", v.overall_accuracy ?? ""],
    ["kappa", v.kappa ?? ""],
    ["n", v.n ?? ""],
  ];
}

function Confusion({ v, name }: { v: Obj; name: string }) {
  const m = v.matrix as number[][];
  const names = (Array.isArray(v.names) ? v.names : Array.isArray(v.labels) ? v.labels : m.map((_, i) => i + 1)).map(String);
  const pa = (v.producers_accuracy ?? {}) as Obj;
  const ua = (v.users_accuracy ?? {}) as Obj;
  const pctv = (x: unknown) => (typeof x === "number" ? `${(x * 100).toFixed(1)}%` : "—");
  return (
    <div className="space-y-2">
      <div className="flex justify-end"><CsvBtn name={name} rows={() => confusionRows(v)} /></div>
      <div className="grid grid-cols-3 gap-1.5">
        <div className="border border-line rounded px-2 py-1"><div className="lbl" title={tr("Overall Accuracy = diagonal yig'indisi / N")}>{tr("Umumiy aniqlik (OA)")}</div><div className="text-sm font-semibold tabular-nums">{pctv(v.overall_accuracy)}</div></div>
        <div className="border border-line rounded px-2 py-1"><div className="lbl">{tr("Kappa (κ)")}</div><div className="text-sm font-semibold tabular-nums">{typeof v.kappa === "number" ? v.kappa.toFixed(3) : "—"}</div></div>
        <div className="border border-line rounded px-2 py-1"><div className="lbl">{tr("Namunalar (N)")}</div><div className="text-sm font-semibold tabular-nums">{num(v.n)}</div></div>
      </div>
      <div className="overflow-auto thin-scroll">
        <table className="tbl">
          <thead>
            <tr><th title={tr("Qatorlar — reference (haqiqiy) sinflar, ustunlar — xarita natijasi")}>{tr("Reference \\ Natija")}</th>{names.map((n) => <th key={n} className="num">{n}</th>)}<th className="num" title={tr("Producer's accuracy — reference sinfning to'g'ri tasniflangan ulushi (1 − PA = omission xatosi)")}>PA</th></tr>
          </thead>
          <tbody>
            {m.map((row, i) => (
              <tr key={i}>
                <th className="font-normal">{names[i]}</th>
                {row.map((c, j) => <td key={j} className={`num ${i === j ? "font-semibold" : ""}`}>{num(c)}</td>)}
                <td className="num">{pctv(pa[names[i]])}</td>
              </tr>
            ))}
            <tr><th title={tr("User's accuracy — xaritadagi sinfning to'g'ri ulushi (1 − UA = commission xatosi)")}>UA</th>{names.map((n) => <td key={n} className="num">{pctv(ua[n])}</td>)}<td /></tr>
          </tbody>
        </table>
      </div>
      {typeof v.matrix_note === "string" && <div className="text-[11px] text-muted">{v.matrix_note}</div>}
      {isObj(v.formulas) && (
        <div className="font-mono text-[11px] bg-panel-2 border border-line rounded px-2 py-1 space-y-0.5">
          {Object.entries(v.formulas).map(([k, f]) => <div key={k}><b>{k}</b> = {String(f)}</div>)}
        </div>
      )}
    </div>
  );
}

function Trace({ v }: { v: { steps: string[]; value?: number; index?: string } }) {
  return (
    <div className="font-mono text-[12px] bg-panel-2 border border-line rounded px-2 py-1.5 space-y-0.5">
      {v.index && <div className="text-muted">{v.index.toUpperCase()} {tr("— bitta piksel uchun hisoblash")}</div>}
      {v.steps.map((s, i) => <div key={i}><span className="text-muted mr-1.5">{i + 1}.</span>{s}</div>)}
    </div>
  );
}

function StatsBlock({ v }: { v: Obj }) {
  const keys = ["count", "min", "max", "mean", "std", "p2", "median", "p98"].filter((k) => k in v);
  return (
    <div className="space-y-1.5">
      <table className="tbl">
        <thead><tr>{keys.map((k) => <th key={k} className="num">{STAT_LABEL[k] ?? k}</th>)}</tr></thead>
        <tbody><tr>{keys.map((k) => <td key={k} className="num">{num(v[k], 4)}</td>)}</tr></tbody>
      </table>
      {isHist(v.histogram) && <HistogramChart counts={v.histogram.counts} edges={v.histogram.edges} height={130} />}
    </div>
  );
}

function Value({ k, v, depth, names }: { k: string; v: unknown; depth: number; names?: string[] }): ReactNode {
  if (isConfusion(v)) return <Confusion v={v} name={k} />;
  if (isTrace(v)) return <Trace v={v} />;
  if (isHist(v)) return <HistogramChart counts={v.counts} edges={v.edges} height={140} />;
  if (isStats(v)) return <StatsBlock v={v} />;
  if (isRows(v)) return <RowsTable rows={v} name={k} />;
  if (isNumMatrix(v)) {
    // yonidagi "names" (masalan o'tish matritsasi) qator/ustun sarlavhasi sifatida ishlatiladi
    const nm = names && names.length === v.length && v.every((r) => r.length === names.length) ? names : null;
    return (
      <div className="space-y-1">
        <div className="flex justify-end"><CsvBtn name={k} rows={() => nm ? [["", ...nm], ...v.map((r, i) => [nm[i], ...r])] : v} /></div>
        <div className="overflow-auto thin-scroll"><table className="tbl">
          {nm && <thead><tr><th><span className="sr-only">{tr("Qator / ustun")}</span></th>{nm.map((n) => <th key={n} className="num">{n}</th>)}</tr></thead>}
          <tbody>
            {v.map((r, i) => <tr key={i}>{nm && <th className="font-normal">{nm[i]}</th>}{r.map((c, j) => <td key={j} className="num">{num(c, 3)}</td>)}</tr>)}
          </tbody>
        </table></div>
      </div>
    );
  }
  if (isObj(v)) {
    const entries = Object.entries(v);
    const simple = entries.filter(([, x]) => !isObj(x) && !(Array.isArray(x) && x.some((y) => typeof y === "object")));
    const complex = entries.filter((e) => !simple.includes(e));
    return (
      <div className="space-y-2">
        {simple.length > 0 && (
          <table className="tbl"><tbody>
            {simple.map(([kk, x]) => <tr key={kk}><th className="!bg-transparent font-normal w-[40%]">{label(kk)}</th><td>{fmt(x)}</td></tr>)}
          </tbody></table>
        )}
        {complex.map(([kk, x]) => (
          <Collapsible key={kk} title={label(kk)} defaultOpen={depth < 1}>
            <Value k={kk} v={x} depth={depth + 1} names={Array.isArray(v.names) ? (v.names as unknown[]).map(String) : undefined} />
          </Collapsible>
        ))}
      </div>
    );
  }
  void k;
  return <div className="text-xs">{fmt(v)}</div>;
}

/** EVI [-1, 1] bilan chegaralanmagan: qiymatlar undan chiqsa, rang shkalasi chekkada kesilishini tushuntiradi. */
function EviScaleNote({ report }: { report: Record<string, unknown> }) {
  const evi = Object.values(report).find((v): v is Obj => isObj(v) && v.index === "evi");
  const st = evi && isObj(evi.stats) ? evi.stats : null;
  const min = typeof st?.min === "number" ? st.min : null;
  const max = typeof st?.max === "number" ? st.max : null;
  if (min === null || max === null || (min >= -1 && max <= 1)) return null;
  return (
    <div className="text-xs border border-warn/50 bg-warn/5 rounded px-2 py-1.5">
      <b>{tr("Rang shkalasi haqida:")}</b> {tr("EVI qiymatlari [-1, 1] dan tashqariga chiqqan (min")}{" "}{num(min, 3)}{tr(", max")}{" "}{num(max, 3)}{tr("). Xaritadagi rang shkalasi [-1, 1] oralig'ida — undan tashqaridagi piksellar chekka rang bilan ko'rsatiladi (kesiladi), GeoTIFF da esa asl qiymatlar saqlangan. Bunday piksellar odatda maxraj (NIR + 6·RED − 7.5·BLUE + 1) kichik bo'lgan juda yorqin yuzalar (tom, bulut) — ularni shubhali deb qarang.")}
    </div>
  );
}

export function JobReport({ report, fileBase = "hisobot" }: { report: Record<string, unknown> | undefined; fileBase?: string }) {
  if (!report || !Object.keys(report).length) return null;
  return (
    <FileBase.Provider value={fileBase}>
    <div className="space-y-2">
      <EviScaleNote report={report} />
      {Object.entries(report).map(([k, v]) => (
        <Collapsible key={k} title={label(k)} defaultOpen>
          <Value k={k} v={v} depth={0} />
        </Collapsible>
      ))}
    </div>
    </FileBase.Provider>
  );
}
