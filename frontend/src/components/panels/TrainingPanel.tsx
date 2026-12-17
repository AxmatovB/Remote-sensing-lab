"use client";
import { tr, haUnit } from "@/lib/i18n";
// O'quv namunalari paneli (QA-M3): to'plamlar, sinflar (nom/rang), xaritada poligon/nuqta chizish,
// namunalar ro'yxati, xulosa va ogohlantirishlar, vektor datasetga eksport, RF/SVM'ni ochish, datasetdan import.
import clsx from "clsx";
import { useEffect, useMemo, useState } from "react";
import { Crosshair, Download, Eye, EyeOff, MapPin, Pentagon, Plus, RefreshCw, Trash2, Upload, Wand2 } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Btn, IconBtn } from "@/components/ui/Button";
import { Collapsible, PanelHeader } from "@/components/ui/Section";
import { Empty, ErrorText, OfflineNotice, Spinner } from "@/components/ui/Feedback";
import { addDatasetToMap } from "@/components/jobs/actions";
import { useDatasetOptions } from "@/components/toolbox/ToolForm";
import { errorText } from "@/lib/api";
import { bboxOf } from "@/lib/geo/bounds";
import { useApp } from "@/lib/store";
import type { Dataset } from "@/lib/types";
import {
  createSet, deleteSet, exportSet, loadSets, refreshActive, removeSample, saveSetMeta, selectSet, trainingApi, useTraining,
  type DrawKind, type TrainingClass, type TrainingSet,
} from "./trainingApi";

const fmtHa = (v: number | null | undefined) => (v === null || v === undefined ? "—" : v >= 100 ? v.toFixed(0) : v >= 1 ? v.toFixed(2) : v.toFixed(3));
const sameClasses = (a: TrainingClass[], b: TrainingClass[]) => JSON.stringify(a) === JSON.stringify(b);

function nextCode(cl: TrainingClass[]): number | null {
  const used = new Set(cl.map((c) => c.code));
  const max = cl.reduce((m, c) => Math.max(m, c.code), 0);
  if (max < 255 && !used.has(max + 1)) return max + 1;
  for (let i = 1; i <= 255; i++) if (!used.has(i)) return i;
  return null;
}

// ---------------------------------------------------------------- sinflar
function ClassEditor({ set }: { set: TrainingSet }) {
  const activeClass = useTraining((s) => s.activeClass);
  const summary = useTraining((s) => s.summary);
  const [draft, setDraft] = useState<TrainingClass[]>(set.classes);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { setDraft(set.classes); setErr(null); }, [set.id, set.classes]);
  const counts = useMemo(() => new Map((summary?.classes ?? []).map((c) => [c.code, c])), [summary]);
  const dirty = !sameClasses(draft, set.classes);
  const upd = (i: number, p: Partial<TrainingClass>) => setDraft((d) => d.map((c, j) => (j === i ? { ...c, ...p } : c)));
  const add = () => {
    const code = nextCode(draft);
    if (code === null) { setErr(tr("Barcha 1–255 kodlar band.")); return; }
    setDraft((d) => [...d, { code, name: tr("Sinf {0}", [code]), color: "#718096" }]);
  };
  const save = async () => {
    setBusy(true); setErr(null);
    try { await saveSetMeta(set.id, { classes: draft }); } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-1.5">
      <div className="text-[11px] text-muted">{tr("Faol sinfni tanlang (doiracha), so'ng xaritada namuna chizing. Kod — natija rasteridagi piksel qiymati (1–255).")}</div>
      <div className="space-y-1">
        {draft.map((c, i) => {
          const n = counts.get(c.code);
          const saved = set.classes.some((x) => x.code === c.code);
          return (
            <div key={c.code} className={clsx("flex items-center gap-1.5 rounded px-1 py-0.5", activeClass === c.code && "bg-accent/10 ring-1 ring-accent/40")}>
              <input type="radio" name="active-class" aria-label={tr("Faol sinf: {0}", [c.name])} disabled={!saved}
                checked={activeClass === c.code} onChange={() => useTraining.getState().set({ activeClass: c.code })} />
              <span className="w-7 text-right font-mono text-[11px] text-muted" title={tr("Sinf kodi")}>{c.code}</span>
              <input type="color" aria-label={tr("{0} rangi", [c.name])} value={c.color} onChange={(e) => upd(i, { color: e.target.value.toLowerCase() })}
                className="h-6 w-7 shrink-0 cursor-pointer rounded border border-line bg-transparent p-0" />
              <input className="inp !h-6 flex-1 min-w-0" value={c.name} maxLength={60} aria-label={tr("Sinf nomi")} onChange={(e) => upd(i, { name: e.target.value })} />
              <span className="w-14 text-right text-[11px] text-muted tabular-nums" title={tr("Poligonlar / nuqtalar")}>
                {n ? `${n.polygons}▱ ${n.points}•` : saved ? "0" : tr("yangi")}
              </span>
              <IconBtn title={n && n.samples > 0 ? tr("Namunasi bor sinfni o'chirib bo'lmaydi") : tr("Sinfni olib tashlash")}
                disabled={!!n && n.samples > 0} onClick={() => setDraft((d) => d.filter((_, j) => j !== i))}>
                <Trash2 size={13} />
              </IconBtn>
            </div>
          );
        })}
      </div>
      <div className="flex gap-1.5">
        <Btn onClick={add}><Plus size={13} /> {tr("Sinf qo'shish")}</Btn>
        <div className="flex-1" />
        {dirty && <Btn onClick={() => setDraft(set.classes)}>{tr("Bekor")}</Btn>}
        <Btn variant="primary" disabled={!dirty || busy} onClick={save}>{busy ? tr("Saqlanmoqda…") : tr("Sinflarni saqlash")}</Btn>
      </div>
      <ErrorText>{err}</ErrorText>
    </div>
  );
}

// ---------------------------------------------------------------- chizish
function DrawControls({ set }: { set: TrainingSet }) {
  const draw = useTraining((s) => s.draw);
  const activeClass = useTraining((s) => s.activeClass);
  const showOnMap = useTraining((s) => s.showOnMap);
  const samples = useTraining((s) => s.samples);
  const cls = set.classes.find((c) => c.code === activeClass);
  const toggle = (k: DrawKind) => {
    const st = useTraining.getState();
    if (st.draw === k) { st.set({ draw: null }); return; }
    const app = useApp.getState();
    if (app.mapTool !== "pan") app.set({ mapTool: "pan" });     // AOI chizish/o'lchash bilan to'qnashmasin
    st.set({ draw: k, showOnMap: true });
  };
  const zoom = () => {
    const b = bboxOf({ type: "FeatureCollection", features: samples });
    if (b) useApp.getState().zoomTo(b);
  };
  return (
    <div className="space-y-1.5">
      <div className="flex items-center gap-1.5 text-xs">
        <span className="text-muted">{tr("Faol sinf:")}</span>
        {cls ? (
          <span className="inline-flex items-center gap-1 font-medium"><span className="inline-block h-3 w-3 rounded-sm" style={{ background: cls.color }} />{cls.name}</span>
        ) : <span className="text-warn">{tr("tanlanmagan")}</span>}
      </div>
      <div className="grid grid-cols-2 gap-1.5">
        <Btn variant={draw === "polygon" ? "primary" : "default"} disabled={!cls} onClick={() => toggle("polygon")}>
          <Pentagon size={13} /> {draw === "polygon" ? tr("To'xtatish") : tr("Poligon chizish")}
        </Btn>
        <Btn variant={draw === "point" ? "primary" : "default"} disabled={!cls} onClick={() => toggle("point")}>
          <MapPin size={13} /> {draw === "point" ? tr("To'xtatish") : tr("Nuqta qo'yish")}
        </Btn>
      </div>
      <div className="flex items-center gap-1.5">
        <Btn onClick={() => useTraining.getState().set({ showOnMap: !showOnMap })}>
          {showOnMap ? <Eye size={13} /> : <EyeOff size={13} />} {showOnMap ? tr("Xaritada ko'rinadi") : tr("Xaritada yashirin")}
        </Btn>
        <Btn disabled={!samples.length} onClick={zoom}><Crosshair size={13} />{" "}{tr("Namunalarga")}</Btn>
      </div>
      <div className="text-[11px] text-muted">
        {tr("Har sinf uchun bir jinsli joylarga (faqat suv, faqat o'simlik va h.k.) hudud bo'ylab tarqalgan 5+ ta kichik poligon chizing. Aralash chegaralardan qoching — chegaradagi piksellar ikki sinf spektrini aralashtiradi.")}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- xulosa
function SummaryView() {
  const summary = useTraining((s) => s.summary);
  if (!summary) return <div className="flex items-center gap-2 text-xs text-muted"><Spinner /> {tr("Xulosa hisoblanmoqda…")}</div>;
  return (
    <div className="space-y-1.5">
      <table className="tbl">
        <thead><tr><th>{tr("Sinf")}</th><th className="text-right">{tr("Poligon")}</th><th className="text-right">{tr("Nuqta")}</th><th className="text-right">{tr("Maydon, ga")}</th></tr></thead>
        <tbody>
          {summary.classes.map((c) => (
            <tr key={c.code}>
              <td><span className="inline-flex items-center gap-1"><span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: c.color }} />{c.name}</span></td>
              <td className="text-right tabular-nums">{c.polygons}</td>
              <td className="text-right tabular-nums">{c.points}</td>
              <td className="text-right tabular-nums">{fmtHa(c.area_ha)}</td>
            </tr>
          ))}
          <tr className="font-semibold">
            <td>{tr("Jami")}</td><td className="text-right">{summary.totals.polygons}</td><td className="text-right">{summary.totals.points}</td>
            <td className="text-right">{fmtHa(summary.totals.area_ha)}</td>
          </tr>
        </tbody>
      </table>
      <div className="text-[10.5px] text-muted">{tr("Maydon geodezik (WGS84 ellipsoidi, PostGIS geography).")}</div>
      <div className="flex items-center gap-1.5 text-xs">
        {summary.ready ? <Badge tone="ok">{tr("RF/SVM uchun tayyor")}</Badge> : <Badge tone="danger">{tr("Hali tayyor emas")}</Badge>}
      </div>
      {summary.warnings.length > 0 && (
        <ul className="space-y-1">
          {summary.warnings.map((w, i) => (
            <li key={i} className={clsx("rounded border px-2 py-1 text-[11px] leading-snug",
              w.level === "error" ? "border-danger/50 text-danger" : w.level === "warning" ? "border-warn/50 text-warn" : "border-line text-muted")}>
              {w.message}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- namunalar ro'yxati
function SampleList({ set }: { set: TrainingSet }) {
  const samples = useTraining((s) => s.samples);
  const highlight = useTraining((s) => s.highlightId);
  const [err, setErr] = useState<string | null>(null);
  const colors = new Map(set.classes.map((c) => [c.code, c.color]));
  if (!samples.length) return <Empty>{tr("Hali namuna yo'q. Yuqoridagi tugmalar bilan xaritada chizing.")}</Empty>;
  return (
    <div className="space-y-1">
      <ErrorText>{err}</ErrorText>
      <div className="max-h-64 overflow-auto thin-scroll space-y-0.5">
        {[...samples].reverse().map((f) => {
          const p = f.properties;
          const isPt = f.geometry.type === "Point" || f.geometry.type === "MultiPoint";
          return (
            <div key={f.id} className={clsx("flex items-center gap-1.5 rounded px-1 py-0.5 text-xs", highlight === f.id ? "bg-accent/15" : "hover:bg-hover")}
              onMouseEnter={() => useTraining.getState().set({ highlightId: f.id })}
              onMouseLeave={() => useTraining.getState().set({ highlightId: null })}>
              <span className="inline-block h-2.5 w-2.5 shrink-0 rounded-sm" style={{ background: colors.get(p.class_code) ?? "#718096" }} />
              <span className="flex-1 truncate" title={p.source === "user" ? tr("Qo'lda chizilgan") : tr("Manba: {0}", [p.source])}>{p.class_name}</span>
              <span className="text-[11px] text-muted tabular-nums">{isPt ? tr("nuqta") : `${fmtHa(p.area_ha)} ${haUnit()}`}</span>
              <IconBtn title={tr("Namunaga yaqinlashtirish")} onClick={() => { const b = bboxOf(f.geometry); if (b) useApp.getState().zoomTo(b); }}><Crosshair size={12} /></IconBtn>
              <IconBtn title={tr("Namunani o'chirish")} onClick={() => { setErr(null); removeSample(f.id).catch((e) => setErr(errorText(e))); }}><Trash2 size={12} /></IconBtn>
            </div>
          );
        })}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- eksport / RF-SVM / import
function topRasterDatasetId(): string | undefined {
  const { layers, datasets } = useApp.getState();
  const l = [...layers].reverse().find((x) => x.kind === "raster" && x.datasetId && x.visible &&
    (datasets.find((d) => d.id === x.datasetId)?.bands.length ?? 0) > 1);
  return l?.datasetId;
}

function ExportBlock({ set }: { set: TrainingSet }) {
  const summary = useTraining((s) => s.summary);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [last, setLast] = useState<{ dataset: Dataset; reused: boolean } | null>(null);
  useEffect(() => { setLast(null); setErr(null); }, [set.id]);

  const doExport = async () => {
    setBusy("export"); setErr(null);
    try { const r = await exportSet(set.id); setLast(r); return r; } catch (e) { setErr(errorText(e)); return null; } finally { setBusy(null); }
  };
  const openTool = async (toolId: "classify.random_forest" | "classify.svm") => {
    const r = await doExport();
    if (!r) return;
    const values: Record<string, unknown> = { training: r.dataset.id };
    const raster = topRasterDatasetId();
    if (raster) values.raster = raster;
    useApp.getState().set({
      toolPreset: { toolId, values, nonce: Date.now() },
      rightPanel: { kind: "tool", toolId },
    });
  };
  return (
    <div className="space-y-1.5">
      <div className="text-[11px] text-muted">
        {tr("Eksport to'plamni oddiy vektor dataset (GeoJSON, EPSG:4326; class_code, class_name, area_ha) qiladi — u RF/SVM'ning \"O'quv namunalari\" kirishiga beriladi. To'plam o'zgarmagan bo'lsa, oldingi dataset qayta ishlatiladi. Datasetda belgi: REAL emas — foydalanuvchi qo'lda belgilagan namunalar.")}
      </div>
      <div className="flex flex-wrap gap-1.5">
        <Btn disabled={!!busy || set.samples === 0} onClick={() => void doExport()}><Download size={13} /> {busy === "export" ? "Eksport…" : tr("Datasetga eksport")}</Btn>
        <Btn variant="primary" disabled={!!busy || !summary?.ready} title={summary?.ready ? "" : tr("Kamida ikki sinfda namuna kerak")}
          onClick={() => void openTool("classify.random_forest")}><Wand2 size={13} /> {tr("RF'ni ochish")}</Btn>
        <Btn disabled={!!busy || !summary?.ready} title={summary?.ready ? "" : tr("Kamida ikki sinfda namuna kerak")}
          onClick={() => void openTool("classify.svm")}>{tr("SVM'ni ochish")}</Btn>
      </div>
      {last && (
        <div className="flex items-center gap-1.5 text-xs border border-line rounded px-2 py-1">
          <span className="flex-1 truncate" title={last.dataset.name}>{last.reused ? tr("Mavjud dataset: ") : tr("Yaratildi: ")}<b>{last.dataset.name}</b></span>
          <Btn onClick={() => addDatasetToMap(last.dataset, true)}>{tr("Xaritaga")}</Btn>
        </div>
      )}
      <ErrorText>{err}</ErrorText>
    </div>
  );
}

function ImportBlock({ set }: { set: TrainingSet }) {
  const { options } = useDatasetOptions("vector");
  const [sel, setSel] = useState("");
  const [replace, setReplace] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const run = async () => {
    setBusy(true); setErr(null); setMsg(null);
    try {
      const r = await trainingApi.importDataset(set.id, sel, replace);
      const sk = Object.values(r.skipped).reduce((a, b) => a + b, 0);
      setMsg(tr("{0} ta namuna import qilindi", [r.imported]) + (sk ? tr(", {0} ta obyekt o'tkazib yuborildi (sinf kodi yo'q yoki geometriya yaroqsiz)", [sk]) : "") +
        (r.added_classes.length ? tr("; yangi sinflar: {0}", [r.added_classes.map((c) => `${c.code} ${c.name}`).join(", ")]) : "") + ".");
      useTraining.setState((s) => ({ sets: [r.set, ...s.sets.filter((x) => x.id !== r.set.id)] }));
      await refreshActive();
    } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-1.5">
      <div className="text-[11px] text-muted">
        {tr("class_code atributli vektor datasetdan namunalarni qo'shish — masalan, \"Reference o'quv namunalari (ESA WorldCover)\" natijasi. Keyin ularni xaritada ko'rib, noto'g'rilarini o'chirishingiz mumkin.")}
      </div>
      <select className="inp" value={sel} onChange={(e) => setSel(e.target.value)} aria-label={tr("Import uchun vektor dataset")}>
        <option value="">{tr("— vektor dataset —")}</option>
        {options.map((o) => <option key={o.id} value={o.id}>{o.name}{o.onMap ? "" : tr(" (xaritada emas)")}</option>)}
      </select>
      <label className="flex items-center gap-1.5 text-xs"><input type="checkbox" checked={replace} onChange={(e) => setReplace(e.target.checked)} />{tr("Mavjud namunalarni almashtirish")}</label>
      <Btn disabled={!sel || busy} onClick={() => void run()}><Upload size={13} /> {busy ? "Import…" : tr("Import qilish")}</Btn>
      {msg && <div className="text-[11px] text-ok">{msg}</div>}
      <ErrorText>{err}</ErrorText>
    </div>
  );
}

// ---------------------------------------------------------------- to'plam sarlavhasi
function SetHeader({ set }: { set: TrainingSet }) {
  const [name, setName] = useState(set.name);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { setName(set.name); }, [set.id, set.name]);
  const rename = async () => {
    const n = name.trim();
    if (!n || n === set.name) { setName(set.name); return; }
    try { await saveSetMeta(set.id, { name: n }); setErr(null); } catch (e) { setErr(errorText(e)); setName(set.name); }
  };
  const del = async () => {
    if (!window.confirm(tr("\"{0}\" to'plami va uning {1} ta namunasi o'chirilsinmi? Eksport qilingan datasetlar qoladi.", [set.name, set.samples]))) return;
    try { await deleteSet(set.id); } catch (e) { setErr(errorText(e)); }
  };
  return (
    <div className="space-y-1">
      <div className="flex items-center gap-1">
        <input className="inp flex-1" value={name} maxLength={200} aria-label={tr("To'plam nomi")}
          onChange={(e) => setName(e.target.value)} onBlur={() => void rename()} onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} />
        <IconBtn title={tr("To'plamni o'chirish")} onClick={() => void del()}><Trash2 size={14} /></IconBtn>
      </div>
      <div className="text-[11px] text-muted">{set.samples} {tr("ta namuna ·")}{" "}{set.polygons} {tr("poligon ·")}{" "}{set.points}{" "}{tr("nuqta")}</div>
      <ErrorText>{err}</ErrorText>
    </div>
  );
}

// ---------------------------------------------------------------- panel
export function TrainingPanel() {
  const sets = useTraining((s) => s.sets);
  const loaded = useTraining((s) => s.loaded);
  const loading = useTraining((s) => s.loading);
  const error = useTraining((s) => s.error);
  const activeSetId = useTraining((s) => s.activeSetId);
  const [newName, setNewName] = useState("");
  const [createErr, setCreateErr] = useState<string | null>(null);
  const active = sets.find((s) => s.id === activeSetId);

  useEffect(() => { if (!loaded) void loadSets(); }, [loaded]);

  const create = async () => {
    setCreateErr(null);
    try { await createSet(newName.trim() || tr("O'quv namunalari")); setNewName(""); } catch (e) { setCreateErr(errorText(e)); }
  };

  return (
    <div className="flex flex-col h-full">
      <PanelHeader title={tr("O'quv namunalari")}>
        <IconBtn title={tr("Yangilash")} onClick={() => { void loadSets(); void refreshActive(); }}><RefreshCw size={13} className={loading ? "animate-spin" : ""} /></IconBtn>
      </PanelHeader>
      <div className="flex-1 overflow-auto thin-scroll p-2 space-y-2.5">
        <OfflineNotice />
        <p className="text-[11px] text-muted leading-snug">
          {tr("Nazoratli klassifikatsiya (Random Forest, SVM) uchun xaritada har sinfga tegishli joylarni belgilang (training samples). Algoritm shu poligonlar ichidagi piksellar spektridan o'rganadi va bir qismini aniqlikni tekshirish uchun ajratadi.")}
        </p>
        <div className="space-y-1">
          <span className="lbl">{tr("To'plam")}</span>
          <select className="inp" value={activeSetId ?? ""} onChange={(e) => selectSet(e.target.value || null)} aria-label={tr("Faol to'plam")}>
            <option value="">{sets.length ? tr("— to'plamni tanlang —") : tr("— to'plam yo'q —")}</option>
            {sets.map((s) => <option key={s.id} value={s.id}>{s.name} ({s.samples})</option>)}
          </select>
          <div className="flex gap-1.5">
            <input className="inp flex-1" placeholder={tr("Yangi to'plam nomi")} value={newName} maxLength={200}
              onChange={(e) => setNewName(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") void create(); }} />
            <Btn onClick={() => void create()}><Plus size={13} />{" "}{tr("Yaratish")}</Btn>
          </div>
          <div className="text-[10.5px] text-muted">{tr("Yangi to'plam 5 ta standart sinf bilan yaratiladi: Suv, O'simlik, Shahar hududi, Ochiq tuproq, Qishloq xo'jaligi.")}</div>
          <ErrorText>{createErr ?? error}</ErrorText>
        </div>

        {!active && loaded && !sets.length && <Empty>{tr("Hali to'plam yo'q — yuqorida yarating.")}</Empty>}

        {active && (
          <>
            <SetHeader set={active} />
            <Collapsible title={tr("Sinflar")} defaultOpen><ClassEditor set={active} /></Collapsible>
            <Collapsible title={tr("Xaritada chizish")} defaultOpen><DrawControls set={active} /></Collapsible>
            <Collapsible title={tr("Xulosa va ogohlantirishlar")} defaultOpen><SummaryView /></Collapsible>
            <Collapsible title={tr("Namunalar ({0})", [active.samples])}><SampleList set={active} /></Collapsible>
            <Collapsible title={tr("Eksport va klassifikatsiya")} defaultOpen><ExportBlock set={active} /></Collapsible>
            <Collapsible title={tr("Datasetdan import")}><ImportBlock set={active} /></Collapsible>
          </>
        )}
      </div>
    </div>
  );
}
