"use client";
import { tr, tx } from "@/lib/i18n";
// Identify (piksel inspektori) paneli — o'ng panel mazmuni.
// Ko'rsatiladigan barcha qiymatlar backend datasetidan (/datasets/{id}/identify) real o'qilgan qiymatlar.
import { useMemo } from "react";
import { LoaderCircle, TriangleAlert, Copy } from "lucide-react";
import { useApp } from "@/lib/store";
import { toDMS } from "@/lib/geo/format";
import { toUtm } from "@/lib/geo/utm";
import { useMapUi, type IdentifyExtra } from "./mapState";
import { PinDatasetButton, PinSceneButton } from "@/components/panels/SpectralPin";

const REFLECTANCE_HINT = /^(coastal|blue|green|red|rededge\d?|nir\d*|nir08|swir\d+|swir16|swir22|b\d+[a]?|pan|cirrus)$/i;

function fmtVal(v: number | string | null | undefined): string {
  if (v === null || v === undefined) return "—";
  if (typeof v === "string") return v;
  if (!Number.isFinite(v)) return tr("NaN (nodata)");
  if (Number.isInteger(v)) return String(v);
  const a = Math.abs(v);
  return a !== 0 && (a < 1e-3 || a >= 1e6) ? v.toExponential(4) : v.toFixed(4);
}

/** To'lqin uzunligi bo'yicha tartiblangan reflectance kanallari bar-grafigi (SVG, kutubxonasiz). */
function BandChart({ values, meta }: { values: Record<string, number | string | null>; meta: NonNullable<IdentifyExtra["bandMeta"]> }) {
  const bars = useMemo(() => {
    const out: { name: string; nm: number; v: number }[] = [];
    for (const m of meta) {
      const v = values[m.name];
      if (typeof v !== "number" || !Number.isFinite(v) || !m.center_nm) continue;
      if (!REFLECTANCE_HINT.test(m.name) && !(m.unit && /reflect/i.test(m.unit))) continue;
      out.push({ name: m.name, nm: m.center_nm, v });
    }
    return out.sort((a, b) => a.nm - b.nm);
  }, [values, meta]);
  if (bars.length < 2) return null;
  const W = 280, H = 120, pad = { l: 34, r: 6, t: 8, b: 30 };
  const vmax = Math.max(0.05, ...bars.map((b) => b.v));
  const vmin = Math.min(0, ...bars.map((b) => b.v));
  const iw = W - pad.l - pad.r, ih = H - pad.t - pad.b;
  const bw = iw / bars.length;
  const y = (v: number) => pad.t + ih - ((v - vmin) / (vmax - vmin)) * ih;
  const ticks = [vmin, (vmin + vmax) / 2, vmax];
  return (
    <figure className="mt-1">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={tr("Kanallar bo'yicha reflectance")}>
        {ticks.map((t, i) => (
          <g key={i}>
            <line x1={pad.l} x2={W - pad.r} y1={y(t)} y2={y(t)} stroke="var(--line)" strokeWidth={0.5} />
            <text x={pad.l - 3} y={y(t) + 3} textAnchor="end" fontSize={8} fill="var(--muted)">{t.toFixed(2)}</text>
          </g>
        ))}
        {bars.map((b, i) => (
          <g key={b.name}>
            <rect x={pad.l + i * bw + bw * 0.15} width={bw * 0.7} y={Math.min(y(b.v), y(0))} height={Math.abs(y(0) - y(b.v))} fill="var(--accent)" opacity={0.85}>
              <title>{`${b.name} · ${b.nm} nm · ${b.v.toFixed(4)}`}</title>
            </rect>
            <text x={pad.l + i * bw + bw / 2} y={H - pad.b + 10} textAnchor="middle" fontSize={7.5} fill="var(--fg)">{b.name}</text>
            <text x={pad.l + i * bw + bw / 2} y={H - pad.b + 19} textAnchor="middle" fontSize={7} fill="var(--muted)">{Math.round(b.nm)}</text>
          </g>
        ))}
      </svg>
      <figcaption className="text-[10px] text-muted">{tr("Reflectance, kanallar markaziy to'lqin uzunligi (nm) bo'yicha tartiblangan.")}</figcaption>
    </figure>
  );
}

export default function IdentifyPanel() {
  const identify = useApp((s) => s.identify);
  const layers = useApp((s) => s.layers);
  const tool = useApp((s) => s.mapTool);
  const set = useApp((s) => s.set);
  const extra = useMapUi((s) => s.identifyExtra);
  const loading = useMapUi((s) => s.identifyLoading);

  if (!identify) {
    return (
      <div className="space-y-2 p-3 text-xs text-muted">
        <p>{tr("Identify asbobini tanlang va xaritadagi nuqtani bosing — ko'rinib turgan raster qatlamlarning kanal qiymatlari va vektor obyektlar atributlari shu yerda chiqadi.")}</p>
        {tool !== "identify" && (
          <button type="button" className="h-7 rounded bg-accent px-2.5 text-xs font-medium text-accent-fg" onClick={() => set({ mapTool: "identify" })}>{tr("Identify asbobini yoqish")}</button>
        )}
      </div>
    );
  }

  const { lon, lat } = identify;
  let utm: ReturnType<typeof toUtm> | null = null;
  try { utm = toUtm(lon, lat); } catch { utm = null; }
  const copy = (t: string) => { void navigator.clipboard?.writeText(t).catch(() => undefined); };

  return (
    <div className="space-y-3 overflow-auto p-3 text-xs text-fg thin-scroll">
      <section className="space-y-1">
        <div className="flex items-center justify-between">
          <h3 className="font-semibold">{tr("Nuqta koordinatasi")}</h3>
          <button type="button" title={tr("Nusxa olish (lat, lon)")} aria-label={tr("Koordinatadan nusxa olish (lat, lon)")} className="rounded p-1 hover:bg-hover" onClick={() => copy(`${lat.toFixed(6)}, ${lon.toFixed(6)}`)}><Copy size={12} /></button>
        </div>
        <table className="tbl">
          <tbody>
            <tr><th>{tr("O'nli (lat, lon)")}</th><td className="num font-mono">{lat.toFixed(6)}, {lon.toFixed(6)}</td></tr>
            <tr><th>DMS</th><td className="num font-mono">{toDMS(lat, "lat", 2)}<br />{toDMS(lon, "lon", 2)}</td></tr>
            {utm && <tr><th>{tr("UTM (")}{utm.epsg})</th><td className="num font-mono">E {utm.easting.toFixed(2)} m<br />N {utm.northing.toFixed(2)} m</td></tr>}
          </tbody>
        </table>
      </section>

      {loading && <div className="flex items-center gap-1.5 text-muted"><LoaderCircle size={13} className="animate-spin" /> {tr("Qiymatlar o'qilmoqda…")}</div>}
      {!loading && identify.results.length === 0 && (
        <div className="text-muted">{tr("Bu nuqtada ko'rinib turgan qatlamlardan qiymat topilmadi (raster dataset qatlami yoqilganini tekshiring).")}</div>
      )}

      {identify.results.map((r) => {
        const ex = extra[r.layerId];
        const layer = layers.find((l) => l.id === r.layerId);
        const entries = Object.entries(r.values);
        const bandMeta = ex?.bandMeta ?? [];
        const metaByName = new Map(bandMeta.map((m) => [m.name, m]));
        return (
          <section key={r.layerId} className="space-y-1.5 rounded border border-line p-2">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="truncate font-semibold" title={r.layerName}>{r.layerName}</div>
                <div className="text-[10px] text-muted">
                  {ex?.kind === "raster" ? tr("Raster dataset") : tr("Vektor qatlam")}
                  {ex?.datasetName && ex.datasetName !== r.layerName ? ` · ${ex.datasetName}` : ""}
                  {layer?.datasetId ? ` · id ${layer.datasetId}` : ""}
                </div>
              </div>
              {ex?.kind === "raster" && !ex.error && (ex.demo || ex.real) && (
                <span className={`shrink-0 rounded px-1.5 text-[10px] font-semibold ${ex.demo ? "bg-warn/20 text-warn" : "bg-ok/15 text-ok"}`}>
                  {ex.demo ? "DEMO" : "REAL"}
                </span>
              )}
            </div>
            {ex?.error && <div className="flex items-start gap-1.5 text-danger"><TriangleAlert size={13} className="mt-px shrink-0" /> {tx(ex.error)}</div>}
            {ex?.kind === "raster" && (ex.x != null || ex.crs) && (
              <div className="text-[11px] text-muted">
                {tr("Piksel joyi:")}{" "}{ex.crs ?? "?"}{ex.x != null && ex.y != null ? ` · x ${fmtVal(ex.x)}, y ${fmtVal(ex.y)}` : ""}
              </div>
            )}
            {entries.length > 0 && (
              <table className="tbl">
                <thead><tr><th>{ex?.kind === "raster" ? "Kanal" : "Atribut"}</th>{ex?.kind === "raster" && <th className="num">nm</th>}<th className="num">{tr("Qiymat")}</th></tr></thead>
                <tbody>
                  {entries.map(([k, v]) => {
                    const m = metaByName.get(k);
                    return (
                      <tr key={k}>
                        <td title={m?.common ?? undefined}>{k}{m?.common && m.common !== k ? <span className="text-muted"> ({m.common})</span> : null}</td>
                        {ex?.kind === "raster" && <td className="num text-muted">{m?.center_nm ? Math.round(m.center_nm) : ""}</td>}
                        <td className="num font-mono">{fmtVal(v)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
            {ex?.indices && Object.keys(ex.indices).length > 0 && (
              <table className="tbl">
                <thead><tr><th>{tr("Indeks")}</th><th className="num">{tr("Qiymat")}</th></tr></thead>
                <tbody>
                  {Object.entries(ex.indices).map(([k, v]) => <tr key={k}><td>{k.toUpperCase()}</td><td className="num font-mono">{fmtVal(v)}</td></tr>)}
                </tbody>
              </table>
            )}
            {ex?.kind === "raster" && bandMeta.length > 0 && <BandChart values={r.values} meta={bandMeta} />}
            {ex?.kind === "raster" && !ex.error && layer?.datasetId && entries.length > 0 && (
              <PinDatasetButton datasetId={layer.datasetId} values={r.values} lon={lon} lat={lat} />
            )}
          </section>
        );
      })}

      {!loading && <PinSceneButton lon={lon} lat={lat} />}

      {identify.results.some((r) => extra[r.layerId]?.kind === "raster" && !extra[r.layerId]?.error) && (
        <p className="text-[10px] text-muted">{tr("Qiymatlar datasetning o'zidan (GeoTIFF) piksel bo'yicha o'qilgan real qiymatlar; reflectance kanallari 0…1 shkalada, \"qa\" — sinf kodlari.")}</p>
      )}
    </div>
  );
}
