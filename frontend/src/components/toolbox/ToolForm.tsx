"use client";
// ToolSpec.params dan avtomatik yasaladigan forma. Raster/vektor kirishlar xaritadagi qatlamlar va
// serverdagi datasetlardan tanlanadi; requires_bands bo'yicha mos kelmaganlari sababi bilan o'chirib qo'yiladi.
import clsx from "clsx";
import { useEffect, useMemo, useState } from "react";
import { Btn } from "@/components/ui/Button";
import { Collapsible } from "@/components/ui/Section";
import { ErrorText } from "@/components/ui/Feedback";
import { api } from "@/lib/api";
import { PARAM_TYPE_LABEL, tr } from "@/lib/i18n";
import { useApp } from "@/lib/store";
import type { Dataset, ToolParam, ToolSpec } from "@/lib/types";
import { exportSet, loadSets, useTraining } from "@/components/panels/trainingApi";

export const INPUT_TYPES = new Set(["raster", "vector", "scene", "aoi"]);
/** O'quv namunalari to'plamini tanlash mumkin bo'lgan vektor kirishlar (RF/SVM). Qiymat: "tset:<id>". */
const TRAINING_INPUTS = new Set(["training", "validation"]);
const TSET = "tset:";

export function datasetBandNames(d: Dataset | undefined): string[] {
  if (!d) return [];
  return Array.from(new Set(d.bands.flatMap((b) => [b.name, b.common].filter((x): x is string => !!x))));
}

export function missingBands(p: ToolParam, d: Dataset | undefined): string[] {
  if (!p.requires_bands?.length || !d) return [];
  const have = datasetBandNames(d);
  return p.requires_bands.filter((b) => !have.includes(b));
}

function optValue(o: unknown): string { return o && typeof o === "object" ? String((o as { value: unknown }).value) : String(o); }
function optLabel(o: unknown): string { return o && typeof o === "object" ? String((o as { label?: unknown; value: unknown }).label ?? (o as { value: unknown }).value) : String(o); }
function optRaw(p: ToolParam, s: string): unknown {
  const o = (p.options ?? []).find((x) => optValue(x) === s);
  return o && typeof o === "object" ? (o as { value: unknown }).value : o ?? s;
}

export function defaultValue(p: ToolParam): unknown {
  if (p.default !== null && p.default !== undefined) return p.default;
  if (p.type === "bool") return false;
  if (p.type === "bands") return [];
  return "";
}

let datasetsPreloaded = false;

/** Raster/vektor tanlash uchun variantlar: xaritadagi dataset qatlamlari + store'dagi datasetlar. */
export function useDatasetOptions(kind: "raster" | "vector") {
  const layers = useApp((s) => s.layers);
  const datasets = useApp((s) => s.datasets);
  useEffect(() => {
    // Serverdagi so'nggi datasetlarni bir marta yuklaymiz (Browser paneli ochilmagan bo'lsa ham tanlash mumkin bo'lsin)
    if (datasetsPreloaded) return;
    datasetsPreloaded = true;
    api.datasets({ limit: 100 })
      .then((r) => r.items.forEach((d) => { if (!useApp.getState().datasets.some((x) => x.id === d.id)) useApp.setState((s) => ({ datasets: [...s.datasets, d] })); }))
      .catch(() => { datasetsPreloaded = false; });
  }, []);
  useEffect(() => {
    // saqlangan loyihadan kelgan qatlamlar uchun dataset metadata'sini yuklaymiz (kanallarni tekshirish uchun)
    const missing = layers.filter((l) => l.datasetId && !useApp.getState().datasets.some((d) => d.id === l.datasetId));
    missing.forEach((l) => api.dataset(l.datasetId!).then((d) => useApp.getState().upsertDataset(d)).catch(() => undefined));
  }, [layers]);
  return useMemo(() => {
    const onMap = [...layers].reverse().filter((l) => l.datasetId && l.kind === kind).map((l) => ({ id: l.datasetId!, name: l.name, onMap: true }));
    const others = datasets.filter((d) => d.kind === kind && !onMap.some((o) => o.id === d.id)).map((d) => ({ id: d.id, name: d.name, onMap: false }));
    return { options: [...onMap, ...others], datasets };
  }, [layers, datasets, kind]);
}

function DatasetSelect({ p, value, onChange }: { p: ToolParam; value: string; onChange: (v: string) => void }) {
  const kind = p.type === "vector" ? "vector" : "raster";
  const { options, datasets } = useDatasetOptions(kind);
  const allLayers = useApp((s) => s.layers);
  const localVectors = useMemo(() => allLayers.filter((l) => !l.datasetId && l.geojson), [allLayers]);
  const aoi = useApp((s) => s.aoi);
  const sel = datasets.find((d) => d.id === value);
  const miss = missingBands(p, sel);
  const trainingInput = kind === "vector" && TRAINING_INPUTS.has(p.name);
  const tsets = useTraining((s) => s.sets);
  const tsetsLoaded = useTraining((s) => s.loaded);
  useEffect(() => { if (trainingInput && !tsetsLoaded) void loadSets(); }, [trainingInput, tsetsLoaded]);
  return (
    <div>
      <select className={clsx("inp", miss.length && "!border-danger")} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{tr("— tanlang —")}</option>
        {options.length > 0 && (
          <optgroup label={kind === "raster" ? tr("Raster datasetlar") : tr("Vektor datasetlar")}>
            {options.map((o) => {
              const d = datasets.find((x) => x.id === o.id);
              const m = missingBands(p, d);
              return <option key={o.id} value={o.id} disabled={m.length > 0}>{o.name}{o.onMap ? "" : tr(" (xaritada emas)")}{m.length ? tr(" — {0} yo'q", [m.join(", ")]) : ""}</option>;
            })}
          </optgroup>
        )}
        {kind === "vector" && (localVectors.length > 0 || aoi) && (
          <optgroup label={tr("Lokal geometriya (GeoJSON)")}>
            {aoi && <option value="aoi:">{tr("Joriy AOI:")}{" "}{aoi.name}</option>}
            {localVectors.map((l) => <option key={l.id} value={`layer:${l.id}`}>{l.name}</option>)}
          </optgroup>
        )}
        {trainingInput && tsets.length > 0 && (
          <optgroup label={tr("O'quv namunalari to'plamlari")}>
            {tsets.map((t) => <option key={t.id} value={`${TSET}${t.id}`} disabled={t.samples === 0}>{t.name} — {t.samples} {tr("ta namuna")}</option>)}
          </optgroup>
        )}
      </select>
      {value.startsWith(TSET) && (
        <div className="text-[11px] text-muted mt-0.5">{tr("Ishga tushirilganda to'plam vektor datasetga eksport qilinadi (o'zgarmagan bo'lsa — oldingi eksport ishlatiladi).")}</div>
      )}
      {p.requires_bands?.length ? (
        <div className={clsx("text-[11px] mt-0.5", miss.length ? "text-danger" : "text-muted")}>
          {miss.length
            ? tr("Tanlangan datasetda {0} kanal(lar)i yo'q. Bu algoritm {1} kanallarini talab qiladi — masalan, Sentinel-2/Landsat sahnasidan \"data.acquire\" bilan olingan reflectance raster.", [miss.join(", "), p.requires_bands.join(", ")])
            : tr("Kerakli kanallar: {0}", [p.requires_bands.join(", ")])}
        </div>
      ) : null}
      {options.length === 0 && <div className="text-[11px] text-muted mt-0.5">{tr("Mos dataset yo'q — avval sahna yuklang yoki boshqa algoritm natijasini oling.")}</div>}
    </div>
  );
}

function BandsWidget({ p, value, onChange, bands }: { p: ToolParam; value: unknown; onChange: (v: unknown) => void; bands: string[] }) {
  const cur = Array.isArray(value) ? (value as string[]) : [];
  if (!bands.length) {
    return <input className="inp" placeholder={tr("kanal nomlari vergul bilan: red, nir")} value={cur.join(", ")} onChange={(e) => onChange(e.target.value.split(",").map((x) => x.trim()).filter(Boolean))} />;
  }
  if (p.type === "band") {
    return (
      <select className="inp" value={String(value ?? "")} onChange={(e) => onChange(e.target.value)}>
        <option value="">{tr("— kanal —")}</option>
        {bands.map((b) => <option key={b} value={b}>{b}</option>)}
      </select>
    );
  }
  return (
    <div className="flex flex-wrap gap-1">
      {bands.map((b) => {
        const on = cur.includes(b);
        return (
          <button key={b} type="button" onClick={() => onChange(on ? cur.filter((x) => x !== b) : [...cur, b])}
            className={clsx("px-1.5 h-6 rounded border text-[11px]", on ? "border-accent bg-accent/15 text-fg" : "border-line text-muted hover:bg-hover")}>{b}</button>
        );
      })}
    </div>
  );
}

export function ParamField({ p, value, onChange, bands }: { p: ToolParam; value: unknown; onChange: (v: unknown) => void; bands: string[] }) {
  const aoi = useApp((s) => s.aoi);
  const scenes = useApp((s) => s.scenes);
  const selectedSceneId = useApp((s) => s.selectedSceneId);
  let input: React.ReactNode;
  switch (p.type) {
    case "raster":
    case "vector":
      input = <DatasetSelect p={p} value={String(value ?? "")} onChange={onChange} />;
      break;
    case "aoi":
      input = aoi ? (
        <div className="text-xs border border-line rounded px-2 py-1 bg-panel-2">{tr("Joriy AOI:")}{" "}<b>{aoi.name}</b>{aoi.info ? ` · ${aoi.info.area_km2.toFixed(2)} km²` : ""}</div>
      ) : (
        <div className="text-xs text-warn border border-warn/40 rounded px-2 py-1 flex items-center justify-between gap-2">
          {tr("AOI belgilanmagan.")}
          <Btn onClick={() => useApp.getState().set({ leftPanel: "aoi" })}>{tr("AOI belgilash")}</Btn>
        </div>
      );
      break;
    case "scene": {
      const v = String(value || selectedSceneId || "");
      input = scenes.length ? (
        <select className="inp" value={v} onChange={(e) => onChange(e.target.value)}>
          <option value="">{tr("— sahna —")}</option>
          {v && !scenes.some((s) => s.id === v) && <option value={v}>{v} {tr("(joriy ro'yxatda yo'q)")}</option>}
          {scenes.map((s) => <option key={s.id} value={s.id}>{s.datetime.slice(0, 10)} · {s.platform ?? ""} · {s.id}</option>)}
        </select>
      ) : (
        <input className="inp font-mono" placeholder={tr("Sahna id (Ma'lumot manbalari panelidan qidiring)")} value={String(value ?? "")} onChange={(e) => onChange(e.target.value)} />
      );
      break;
    }
    case "number":
    case "integer":
      input = <input className="inp" type="number" step={p.type === "integer" ? 1 : "any"} min={p.min ?? undefined} max={p.max ?? undefined}
        value={value === "" || value === null || value === undefined ? "" : String(value)}
        onChange={(e) => onChange(e.target.value === "" ? "" : Number(e.target.value))} />;
      break;
    case "bool":
      input = <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={!!value} onChange={(e) => onChange(e.target.checked)} />{p.label}</label>;
      break;
    case "enum":
      input = (
        <select className="inp" value={value === undefined || value === null ? "" : optValue(value)} onChange={(e) => onChange(optRaw(p, e.target.value))}>
          {!p.required && <option value="">—</option>}
          {(p.options ?? []).map((o) => <option key={optValue(o)} value={optValue(o)}>{optLabel(o)}</option>)}
        </select>
      );
      break;
    case "bands":
    case "band":
      input = <BandsWidget p={p} value={value} onChange={onChange} bands={bands} />;
      break;
    case "expression":
      input = (
        <div>
          <textarea className="inp" rows={2} spellCheck={false} value={String(value ?? "")} onChange={(e) => onChange(e.target.value)} placeholder={tr("(nir - red) / (nir + red)")} />
          {bands.length > 0 && <div className="text-[11px] text-muted mt-0.5">{tr("Mavjud kanallar:")}{" "}<span className="font-mono">{bands.join(", ")}</span></div>}
        </div>
      );
      break;
    case "json":
      input = <textarea className="inp" rows={4} spellCheck={false} value={typeof value === "string" ? value : JSON.stringify(value ?? null, null, 1)} onChange={(e) => onChange(e.target.value)} />;
      break;
    default:
      input = <input className="inp" value={String(value ?? "")} onChange={(e) => onChange(e.target.value)} />;
  }
  return (
    <div>
      {p.type !== "bool" && (
        <span className="lbl" title={PARAM_TYPE_LABEL[p.type] ?? p.type}>
          {p.label}{p.required && p.type !== "aoi" ? <span className="text-danger"> *</span> : null}
          {(p.min !== null || p.max !== null) && (p.type === "number" || p.type === "integer") ? <span className="ml-1">[{p.min ?? "−∞"} … {p.max ?? "∞"}]</span> : null}
        </span>
      )}
      {input}
      {p.description && <div className="text-[11px] text-muted mt-0.5">{p.description}</div>}
    </div>
  );
}

/** Forma qiymatlarini backend uchun {inputs, params} ga aylantiradi. Xato bo'lsa matn qaytaradi. */
export function buildJobPayload(spec: ToolSpec, values: Record<string, unknown>): { inputs: Record<string, unknown>; params: Record<string, unknown> } | string {
  const st = useApp.getState();
  const inputs: Record<string, unknown> = {};
  const params: Record<string, unknown> = {};
  for (const p of spec.params) {
    const v = values[p.name];
    if (INPUT_TYPES.has(p.type)) {
      if (p.type === "aoi") {
        if (!st.aoi) { if (p.required) return tr("\"{0}\": AOI belgilanmagan.", [p.label]); continue; }
        inputs[p.name] = st.aoi.geometry;
      } else if (p.type === "scene") {
        const sid = String(v || st.selectedSceneId || "");
        if (!sid) { if (p.required) return tr("\"{0}\": sahna tanlanmagan.", [p.label]); continue; }
        inputs[p.name] = sid;
      } else {
        const s = String(v ?? "");
        if (!s) { if (p.required) return tr("\"{0}\" tanlanmagan.", [p.label]); continue; }
        if (s === "aoi:") inputs[p.name] = st.aoi ? { type: "Feature", properties: { name: st.aoi.name }, geometry: st.aoi.geometry } : null;
        else if (s.startsWith("layer:")) inputs[p.name] = st.layers.find((l) => l.id === s.slice(6))?.geojson ?? null;
        else {
          const d = st.datasets.find((x) => x.id === s);
          const miss = missingBands(p, d);
          if (miss.length) return tr("\"{0}\": tanlangan datasetda {1} kanal(lar)i yo'q.", [p.label, miss.join(", ")]);
          inputs[p.name] = s;
        }
      }
      continue;
    }
    if (p.type === "json" && typeof v === "string") {
      if (!v.trim()) { if (p.required) return tr("\"{0}\" bo'sh.", [p.label]); continue; }
      try { params[p.name] = JSON.parse(v); } catch { return tr("\"{0}\": JSON noto'g'ri.", [p.label]); }
      continue;
    }
    if (v === "" || v === undefined || (Array.isArray(v) && v.length === 0 && p.type === "bands" && !p.required)) {
      if (p.required && p.default === null && p.type !== "bool") return tr("\"{0}\" majburiy.", [p.label]);
      continue;
    }
    params[p.name] = v;
  }
  return { inputs, params };
}

export function ToolForm({ spec, hidden = [], presets = {}, submitLabel = tr("Ishga tushirish"), onSubmit, busy }: {
  spec: ToolSpec;
  hidden?: string[];
  presets?: Record<string, unknown>;
  submitLabel?: string;
  busy?: boolean;
  onSubmit: (payload: { inputs: Record<string, unknown>; params: Record<string, unknown> }) => Promise<void>;
}) {
  const [values, setValues] = useState<Record<string, unknown>>(() => {
    const v: Record<string, unknown> = {};
    spec.params.forEach((p) => { v[p.name] = presets[p.name] ?? defaultValue(p); });
    return v;
  });
  const [err, setErr] = useState<string | null>(null);
  const datasets = useApp((s) => s.datasets);
  const scenes = useApp((s) => s.scenes);
  const selectedSceneId = useApp((s) => s.selectedSceneId);
  const identify = useApp((s) => s.identify);
  const firstRaster = spec.params.find((p) => p.type === "raster");
  const sceneParam = spec.params.find((p) => p.type === "scene");
  const bands = useMemo(() => {
    const d = firstRaster ? datasets.find((x) => x.id === values[firstRaster.name]) : undefined;
    if (d) return d.bands.map((b) => b.name);
    // sahnadan o'qiladigan tool'lar (data.acquire): tanlangan sahnaning kanallari
    if (sceneParam) {
      const sid = String(presets[sceneParam.name] ?? values[sceneParam.name] ?? selectedSceneId ?? "");
      return scenes.find((x) => x.id === sid)?.bands ?? [];
    }
    return [];
  }, [firstRaster, sceneParam, datasets, values, presets, scenes, selectedSceneId]);
  const hasPoint = spec.params.some((p) => p.name === "lon") && spec.params.some((p) => p.name === "lat");
  const pointPicker = hasPoint ? (
    <div className="flex items-center gap-2 text-[11px] text-muted">
      <span className="flex-1">{tr("Piksel nuqtasi (lon/lat): xaritada Identify vositasi bilan nuqtani bosing.")}</span>
      <Btn disabled={!identify} onClick={() => identify && setValues((s) => ({ ...s, lon: Number(identify.lon.toFixed(6)), lat: Number(identify.lat.toFixed(6)) }))}>
        {tr("Identify nuqtasini olish")}
      </Btn>
    </div>
  ) : null;
  const fieldOf = (p: ToolParam) => (
    <div key={p.name} className="space-y-1">
      {p.name === "lon" && pointPicker}
      <ParamField p={p} value={values[p.name]} onChange={(v) => set(p.name, v)} bands={bands} />
    </div>
  );

  const set = (k: string, v: unknown) => setValues((s) => ({ ...s, [k]: v }));
  // Boshqa paneldan oldindan to'ldirish (masalan, O'quv namunalari → "RF'ni ochish": eksport qilingan dataset)
  const preset = useApp((s) => s.toolPreset);
  useEffect(() => {
    if (!preset || preset.toolId !== spec.id) return;
    setValues((s) => ({ ...s, ...preset.values }));
    useApp.getState().set({ toolPreset: null });
  }, [preset, spec.id]);
  const visible = spec.params.filter((p) => !hidden.includes(p.name));
  const basic = visible.filter((p) => !p.advanced);
  const adv = visible.filter((p) => p.advanced);

  const submit = async () => {
    setErr(null);
    const vals: Record<string, unknown> = { ...values, ...presets };
    // o'quv namunalari to'plami tanlangan bo'lsa — avval vektor datasetga eksport (dataset id bilan almashtiriladi)
    for (const [k, v] of Object.entries(vals)) {
      if (typeof v !== "string" || !v.startsWith(TSET)) continue;
      try { vals[k] = (await exportSet(v.slice(TSET.length))).dataset.id; } catch (e) { setErr(tr("O'quv namunalarini eksport qilib bo'lmadi: {0}", [e instanceof Error ? e.message : String(e)])); return; }
    }
    const payload = buildJobPayload(spec, vals);
    if (typeof payload === "string") { setErr(payload); return; }
    try { await onSubmit(payload); } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  };

  return (
    <div className="space-y-2.5">
      {basic.map(fieldOf)}
      {adv.length > 0 && (
        <Collapsible title={tr("Qo'shimcha sozlamalar ({0})", [adv.length])}>
          <div className="space-y-2.5">
            {adv.map(fieldOf)}
          </div>
        </Collapsible>
      )}
      <ErrorText>{err}</ErrorText>
      <Btn variant="primary" className="w-full" disabled={busy} onClick={submit}>{busy ? tr("Yuborilmoqda…") : submitLabel}</Btn>
    </div>
  );
}
