"use client";
// Raster/vektor uslub muharriri. O'zgarish PATCH /datasets/{id} ga yoziladi va layer.style yangilanadi (tile'lar qayta chiziladi).
import { Plus, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Btn, IconBtn } from "@/components/ui/Button";
import { ErrorText } from "@/components/ui/Feedback";
import { api, errorText } from "@/lib/api";
import { CMAP_STOPS, COLORMAPS, cmapGradient, tr } from "@/lib/i18n";
import { useApp } from "@/lib/store";
import type { Dataset, LayerStyle, MapLayer } from "@/lib/types";

interface Preset { key: string; label: string; bands: string[] }

/** /reference/composites javobini {key,label,bands}[] ga keltiradi (S2 yoki Landsat). */
function parsePresets(r: unknown, collectionHint: string): Preset[] {
  if (!r || typeof r !== "object") return [];
  const o = r as Record<string, unknown>;
  const pick = (v: unknown): Preset[] => {
    if (Array.isArray(v)) return v.flatMap((x) => (x && typeof x === "object" && Array.isArray((x as Preset).bands) ? [{ key: String((x as Preset).key ?? (x as Preset).label), label: String((x as Preset).label ?? (x as Preset).key), bands: (x as Preset).bands }] : []));
    if (v && typeof v === "object") return Object.entries(v as Record<string, { label?: string; bands?: string[] }>).flatMap(([k, x]) => (x && Array.isArray(x.bands) ? [{ key: k, label: x.label ?? k, bands: x.bands }] : []));
    return [];
  };
  const landsat = /landsat/i.test(collectionHint);
  const keys = Object.keys(o);
  const k = keys.find((x) => (landsat ? /landsat/i.test(x) : /sentinel|s2/i.test(x))) ?? keys[0];
  const direct = pick(o);
  return k && direct.length === 0 ? pick(o[k]) : direct;
}

function bandStat(ds: Dataset | undefined, band: string | undefined, key: "p2" | "p98" | "min" | "max"): number | undefined {
  const s = band ? (ds?.stats?.[band] as Record<string, unknown> | undefined) : undefined;
  const v = s?.[key];
  return typeof v === "number" ? v : undefined;
}

export function CmapPreview({ name, className }: { name: string; className?: string }) {
  return <div className={className ?? "h-3 w-full rounded border border-line"} style={{ background: cmapGradient(name) }} />;
}

export function StyleEditor({ layer, dataset }: { layer: MapLayer; dataset?: Dataset }) {
  const bandNames = useMemo(() => dataset?.bands.map((b) => b.name) ?? ((layer.meta?.bands as string[] | undefined) ?? []), [dataset, layer.meta]);
  const isVector = layer.kind !== "raster";
  const [style, setStyle] = useState<LayerStyle>(() => layer.style ?? (isVector ? { type: "vector", fill: "#3b82f6", stroke: "#1d4ed8" } : { type: "singleband", band: bandNames[0], cmap: "gray" }));
  const [presets, setPresets] = useState<Preset[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => { if (layer.style) setStyle(layer.style); }, [layer.style]);
  useEffect(() => {
    if (isVector) return;
    const hint = String((dataset?.provenance?.scene_ids ?? [])[0] ?? dataset?.name ?? "");
    api.referenceComposites().then((r) => setPresets(parsePresets(r, hint))).catch(() => setPresets([]));
  }, [isVector, dataset]);

  const apply = async (s: LayerStyle) => {
    setErr(null);
    setSaving(true);
    try {
      if (layer.datasetId) {
        const d = await api.patchDataset(layer.datasetId, { style: s });
        useApp.getState().upsertDataset(d);
        useApp.getState().updateLayer(layer.id, { style: d.style ?? s });
      } else {
        useApp.getState().updateLayer(layer.id, { style: s });
      }
    } catch (e) {
      setErr(errorText(e));
    } finally {
      setSaving(false);
    }
  };

  const num = (v: string) => (v === "" ? undefined : Number(v));
  const arr = (v: number | number[] | undefined, i: number) => (Array.isArray(v) ? v[i] : v);
  const setArr = (key: "min" | "max", i: number, v: number | undefined) => {
    const cur = Array.isArray(style[key]) ? [...(style[key] as number[])] : [0, 0, 0].map((_, k) => arr(style[key], k) ?? 0);
    cur[i] = v ?? 0;
    setStyle({ ...style, [key]: cur });
  };

  if (isVector) {
    return (
      <div className="space-y-2 text-xs">
        <div className="grid grid-cols-2 gap-2">
          <label><span className="lbl">{tr("To'ldirish (fill)")}</span><input type="color" className="inp !p-0.5" value={style.fill ?? "#3b82f6"} onChange={(e) => setStyle({ ...style, type: "vector", fill: e.target.value })} /></label>
          <label><span className="lbl">{tr("Chegara (stroke)")}</span><input type="color" className="inp !p-0.5" value={style.stroke ?? "#1d4ed8"} onChange={(e) => setStyle({ ...style, type: "vector", stroke: e.target.value })} /></label>
        </div>
        <ErrorText>{err}</ErrorText>
        <Btn variant="primary" disabled={saving} onClick={() => apply({ ...style, type: "vector" })}>{saving ? tr("Saqlanmoqda…") : tr("Qo'llash")}</Btn>
      </div>
    );
  }

  const rgb = style.bands ?? ["red", "green", "blue"].filter((b) => bandNames.includes(b));
  return (
    <div className="space-y-2.5 text-xs">
      <div>
        <span className="lbl">{tr("Ko'rsatish turi (Render type)")}</span>
        <select className="inp" value={style.type} onChange={(e) => {
          const t = e.target.value as LayerStyle["type"];
          if (t === "rgb") {
            const b = ["red", "green", "blue"].every((x) => bandNames.includes(x)) ? ["red", "green", "blue"] : bandNames.slice(0, 3);
            setStyle({ type: "rgb", bands: b, min: b.map((x) => bandStat(dataset, x, "p2") ?? 0), max: b.map((x) => bandStat(dataset, x, "p98") ?? 1) });
          } else if (t === "singleband") {
            const b = style.band ?? bandNames[0];
            setStyle({ type: "singleband", band: b, min: bandStat(dataset, b, "p2"), max: bandStat(dataset, b, "p98"), cmap: style.cmap ?? "gray" });
          } else {
            setStyle({ ...style, type: "classes", classes: style.classes ?? [] });
          }
        }}>
          <option value="rgb" disabled={bandNames.length < 3}>{tr("Ko'p kanalli rang (Multiband RGB)")}</option>
          <option value="singleband">{tr("Bitta kanal (Singleband pseudocolor)")}</option>
          <option value="classes">{tr("Sinflar (Paletted / classes)")}</option>
        </select>
      </div>

      {style.type === "rgb" && (
        <>
          {presets.length > 0 && (
            <div>
              <span className="lbl">{tr("Kanal kombinatsiyasi (preset)")}</span>
              <select className="inp" value="" onChange={(e) => {
                const p = presets.find((x) => x.key === e.target.value);
                if (!p) return;
                setStyle({ ...style, type: "rgb", bands: p.bands, min: p.bands.map((x) => bandStat(dataset, x, "p2") ?? 0), max: p.bands.map((x) => bandStat(dataset, x, "p98") ?? 1) });
              }}>
                <option value="">{tr("— tanlang —")}</option>
                {presets.map((p) => {
                  const ok = p.bands.every((b) => bandNames.includes(b));
                  return <option key={p.key} value={p.key} disabled={!ok}>{p.label}{ok ? "" : tr(" (kanal yo'q)")}</option>;
                })}
              </select>
            </div>
          )}
          {[tr("Qizil (R)"), tr("Yashil (G)"), tr("Ko'k (B)")].map((lab, i) => (
            <div key={i} className="grid grid-cols-[1fr_70px_70px] gap-1 items-end">
              <label><span className="lbl">{lab}</span>
                <select className="inp" value={rgb[i] ?? ""} onChange={(e) => { const b = [...rgb]; b[i] = e.target.value; setStyle({ ...style, bands: b }); }}>
                  {bandNames.map((b) => <option key={b} value={b}>{b}</option>)}
                </select>
              </label>
              <label><span className="lbl">min</span><input className="inp" type="number" step="any" value={arr(style.min, i) ?? ""} onChange={(e) => setArr("min", i, num(e.target.value))} /></label>
              <label><span className="lbl">max</span><input className="inp" type="number" step="any" value={arr(style.max, i) ?? ""} onChange={(e) => setArr("max", i, num(e.target.value))} /></label>
            </div>
          ))}
          <Btn onClick={() => setStyle({ ...style, min: rgb.map((x) => bandStat(dataset, x, "p2") ?? 0), max: rgb.map((x) => bandStat(dataset, x, "p98") ?? 1) })}>
            {tr("2–98% cho'zish (statistikadan)")}
          </Btn>
        </>
      )}

      {style.type === "singleband" && (
        <>
          <label className="block"><span className="lbl">{tr("Kanal")}</span>
            <select className="inp" value={style.band ?? ""} onChange={(e) => setStyle({ ...style, band: e.target.value })}>
              {bandNames.map((b) => <option key={b} value={b}>{b}</option>)}
            </select>
          </label>
          <div className="grid grid-cols-2 gap-1">
            <label><span className="lbl">min</span><input className="inp" type="number" step="any" value={arr(style.min, 0) ?? ""} onChange={(e) => setStyle({ ...style, min: num(e.target.value) })} /></label>
            <label><span className="lbl">max</span><input className="inp" type="number" step="any" value={arr(style.max, 0) ?? ""} onChange={(e) => setStyle({ ...style, max: num(e.target.value) })} /></label>
          </div>
          <div className="flex gap-1">
            <Btn onClick={() => setStyle({ ...style, min: bandStat(dataset, style.band, "p2"), max: bandStat(dataset, style.band, "p98") })}>2–98%</Btn>
            <Btn onClick={() => setStyle({ ...style, min: bandStat(dataset, style.band, "min"), max: bandStat(dataset, style.band, "max") })}>min–max</Btn>
          </div>
          <div>
            <span className="lbl">{tr("Rang shkalasi (colormap)")}</span>
            <div className="grid grid-cols-2 gap-1">
              {COLORMAPS.map((c) => (
                <button type="button" key={c} onClick={() => setStyle({ ...style, cmap: c })}
                  className={`text-left rounded border px-1.5 py-1 ${style.cmap === c ? "border-accent" : "border-line hover:bg-hover"}`}>
                  <div className="text-[11px] mb-0.5">{c}</div>
                  <CmapPreview name={c} className="h-2 w-full rounded-sm" />
                </button>
              ))}
            </div>
          </div>
        </>
      )}

      {style.type === "classes" && (
        <div className="space-y-1">
          <span className="lbl">{tr("Sinflar legendasi (qiymat — nom — rang)")}</span>
          {(style.classes ?? []).map((c, i) => (
            <div key={i} className="grid grid-cols-[52px_1fr_36px_24px] gap-1 items-center">
              <input className="inp" type="number" value={c.value} onChange={(e) => { const cl = [...(style.classes ?? [])]; cl[i] = { ...c, value: Number(e.target.value) }; setStyle({ ...style, classes: cl }); }} />
              <input className="inp" value={c.label} onChange={(e) => { const cl = [...(style.classes ?? [])]; cl[i] = { ...c, label: e.target.value }; setStyle({ ...style, classes: cl }); }} />
              <input type="color" className="h-6 w-9 border border-line rounded bg-transparent" value={c.color} onChange={(e) => { const cl = [...(style.classes ?? [])]; cl[i] = { ...c, color: e.target.value }; setStyle({ ...style, classes: cl }); }} />
              <IconBtn title={tr("Sinfni o'chirish")} onClick={() => setStyle({ ...style, classes: (style.classes ?? []).filter((_, k) => k !== i) })}><Trash2 size={12} /></IconBtn>
            </div>
          ))}
          <Btn onClick={() => {
            const cl = style.classes ?? [];
            const next = cl.length ? Math.max(...cl.map((c) => c.value)) + 1 : 1;
            const pal = ["#2166ac", "#1a9850", "#d73027", "#dfc27d", "#a6d96a", "#984ea3", "#ff7f00", "#999999"];
            setStyle({ ...style, classes: [...cl, { value: next, label: tr("Sinf {0}", [next]), color: pal[(next - 1) % pal.length] }] });
          }}><Plus size={12} /> {tr("Sinf qo'shish")}</Btn>
        </div>
      )}

      <ErrorText>{err}</ErrorText>
      <div className="flex gap-1.5">
        <Btn variant="primary" disabled={saving} onClick={() => apply(style)}>{saving ? tr("Saqlanmoqda…") : tr("Qo'llash")}</Btn>
        {layer.style && <Btn onClick={() => setStyle(layer.style!)}>{tr("Qaytarish")}</Btn>}
      </div>
    </div>
  );
}

/** Legend: joriy uslubga ko'ra. */
export function Legend({ style }: { style?: LayerStyle }) {
  if (!style) return null;
  if (style.type === "classes" && style.classes?.length) {
    return (
      <div className="space-y-0.5">
        {style.classes.map((c) => (
          <div key={c.value} className="flex items-center gap-1.5 text-xs">
            <span className="h-3 w-3 rounded-sm border border-line" style={{ background: c.color }} />
            <span className="tabular-nums text-muted w-6">{c.value}</span>{c.label}
          </div>
        ))}
      </div>
    );
  }
  if (style.type === "singleband") {
    const mn = Array.isArray(style.min) ? style.min[0] : style.min;
    const mx = Array.isArray(style.max) ? style.max[0] : style.max;
    return (
      <div>
        <CmapPreview name={style.cmap && CMAP_STOPS[style.cmap] ? style.cmap : "gray"} />
        <div className="flex justify-between text-[11px] text-muted tabular-nums mt-0.5"><span>{mn ?? "—"}</span><span>{style.band}</span><span>{mx ?? "—"}</span></div>
      </div>
    );
  }
  if (style.type === "rgb") return <div className="text-xs text-muted">R: {style.bands?.[0]} · G: {style.bands?.[1]} · B: {style.bands?.[2]}</div>;
  return null;
}
