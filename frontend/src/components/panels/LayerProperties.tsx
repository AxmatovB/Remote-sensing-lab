"use client";
import { tr } from "@/lib/i18n";
// Qatlam xususiyatlari (o'ng panel): metadata, provenance, kanallar, statistika/gistogramma, uslub.
import clsx from "clsx";
import { useEffect, useMemo, useState } from "react";
import { ProvenanceBadge } from "@/components/ui/Badge";
import { HistogramChart } from "@/components/ui/Chart";
import { Empty, ErrorText, Spinner } from "@/components/ui/Feedback";
import { KV } from "@/components/ui/Section";
import { api, errorText } from "@/lib/api";
import { num, dateTime } from "@/lib/format";
import { useApp } from "@/lib/store";
import type { Dataset, MapLayer } from "@/lib/types";
import { Legend, StyleEditor } from "./StyleEditor";
import { addDatasetIdToMap } from "@/components/jobs/actions";

type Tab = "info" | "stats" | "style";

interface BandStats { count?: number; min?: number; max?: number; mean?: number; std?: number; p2?: number; p98?: number; median?: number; histogram?: { counts: number[]; edges: number[] } }

function StatsView({ ds }: { ds: Dataset }) {
  const bands = useMemo(() => Object.entries(ds.stats ?? {}).filter(([, v]) => v && typeof v === "object") as [string, BandStats][], [ds.stats]);
  const [band, setBand] = useState(bands[0]?.[0] ?? "");
  const s = bands.find(([b]) => b === band)?.[1];
  const scalars = Object.entries(ds.stats ?? {}).filter(([, v]) => typeof v !== "object");
  if (!bands.length && !scalars.length) return <Empty>{tr("Bu dataset uchun statistika saqlanmagan.")}</Empty>;
  return (
    <div className="space-y-2">
      {scalars.length > 0 && <KV rows={scalars.map(([k, v]) => [k, num(v)])} />}
      {bands.length > 0 && (
        <>
          <select className="inp" value={band} onChange={(e) => setBand(e.target.value)}>
            {bands.map(([b]) => <option key={b} value={b}>{b}</option>)}
          </select>
          {s && (
            <>
              <table className="tbl">
                <thead><tr><th>min</th><th>max</th><th>{tr("o'rtacha")}</th><th>σ</th></tr></thead>
                <tbody><tr><td className="num">{num(s.min, 4)}</td><td className="num">{num(s.max, 4)}</td><td className="num">{num(s.mean, 4)}</td><td className="num">{num(s.std, 4)}</td></tr></tbody>
                <thead><tr><th>P2</th><th>{tr("mediana")}</th><th>P98</th><th>{tr("piksel")}</th></tr></thead>
                <tbody><tr><td className="num">{num(s.p2, 4)}</td><td className="num">{num(s.median, 4)}</td><td className="num">{num(s.p98, 4)}</td><td className="num">{num(s.count)}</td></tr></tbody>
              </table>
              {s.histogram?.counts && s.histogram.edges && (
                <div>
                  <div className="lbl">{tr("Gistogramma (")}{band})</div>
                  <HistogramChart counts={s.histogram.counts} edges={s.histogram.edges} />
                </div>
              )}
            </>
          )}
        </>
      )}
    </div>
  );
}

function InfoView({ layer, ds }: { layer: MapLayer; ds?: Dataset }) {
  const datasets = useApp((s) => s.datasets);
  if (!ds) {
    return (
      <KV rows={[
        ["Nomi", layer.name],
        ["Turi", layer.kind],
        ["Manba", layer.datasetId ? tr("server dataset") : tr("lokal (brauzerda)")],
        [tr("Obyektlar soni"), layer.geojson && "features" in layer.geojson ? layer.geojson.features.length : layer.geojson ? 1 : "—"],
        [tr("Chegara (bbox)"), layer.bounds ? layer.bounds.map((x) => x.toFixed(4)).join(", ") : "—"],
      ]} />
    );
  }
  const p = ds.provenance ?? { real: false, demo: false };
  return (
    <div className="space-y-3">
      <KV rows={[
        ["Nomi", ds.name],
        [tr("Turi / format"), `${ds.kind} · ${ds.format}`],
        ["CRS", ds.crs],
        [tr("O'lcham"), ds.width ? tr("{0} × {1} piksel", [ds.width, ds.height]) : "—"],
        [tr("Piksel o'lchami"), ds.pixel_size ? `${num(ds.pixel_size, 2)} m` : "—"],
        [tr("Chegara (lon/lat)"), ds.bounds_lonlat ? ds.bounds_lonlat.map((x) => x.toFixed(4)).join(", ") : "—"],
        ["Yaratilgan", dateTime(ds.created_at)],
        [tr("Dataset id"), <span key="id" className="font-mono text-[11px]">{ds.id}</span>],
      ]} />
      <div>
        <div className="flex items-center gap-2 mb-1"><span className="text-xs font-semibold">{tr("Kelib chiqishi (Provenance)")}</span><ProvenanceBadge provenance={p} /></div>
        <KV rows={[
          ["Provayder", p.provider],
          ["Algoritm", p.tool_id],
          ["Sahnalar", p.scene_ids?.length ? <span key="s" className="font-mono text-[11px]">{p.scene_ids.join(", ")}</span> : "—"],
          ["Parametrlar", p.params && Object.keys(p.params).length ? <code key="p" className="text-[11px] break-all">{JSON.stringify(p.params)}</code> : "—"],
          [tr("Ota datasetlar"), p.parent_ids?.length ? (
            <div key="par" className="flex flex-col gap-0.5">
              {p.parent_ids.map((id) => (
                <button key={id} type="button" className="text-left text-accent hover:underline text-[11px] font-mono" title={tr("Xaritaga qo'shish")} onClick={() => addDatasetIdToMap(id)}>
                  {datasets.find((d) => d.id === id)?.name ?? id}
                </button>
              ))}
            </div>
          ) : "—"],
        ]} />
      </div>
      {ds.bands.length > 0 && (
        <div>
          <div className="text-xs font-semibold mb-1">{tr("Kanallar (")}{ds.bands.length})</div>
          <table className="tbl">
            <thead><tr><th>#</th><th>{tr("Nomi")}</th><th>{tr("Umumiy nom")}</th><th className="num">{tr("λ, nm")}</th><th>{tr("Tavsif")}</th></tr></thead>
            <tbody>
              {ds.bands.map((b, i) => (
                <tr key={b.name}><td>{i + 1}</td><td>{b.name}</td><td>{b.common ?? "—"}</td><td className="num">{b.center_nm ?? "—"}</td><td>{b.description ?? ""}{b.unit ? ` (${b.unit})` : ""}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

export function LayerProperties({ layerId }: { layerId: string }) {
  const layer = useApp((s) => s.layers.find((l) => l.id === layerId));
  const cached = useApp((s) => (layer?.datasetId ? s.datasets.find((d) => d.id === layer.datasetId) : undefined));
  const [tab, setTab] = useState<Tab>("info");
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const datasetId = layer?.datasetId;

  useEffect(() => {
    if (!datasetId) return;
    let alive = true;
    setLoading(true);
    setErr(null);
    api.dataset(datasetId)
      .then((d) => { if (alive) useApp.getState().upsertDataset(d); })
      .catch((e) => { if (alive) setErr(errorText(e)); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [datasetId]);

  if (!layer) return <Empty>{tr("Qatlam topilmadi (olib tashlangan bo'lishi mumkin).")}</Empty>;
  const tabs: [Tab, string][] = [["info", tr("Ma'lumot")], ["stats", "Statistika"], ["style", "Uslub"]];
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2">
        <div className="text-sm font-semibold truncate flex-1" title={layer.name}>{layer.name}</div>
        {loading && <Spinner />}
      </div>
      <Legend style={layer.style} />
      <div className="flex border-b border-line">
        {tabs.map(([k, l]) => (
          <button key={k} type="button" onClick={() => setTab(k)} disabled={k === "stats" && !cached}
            className={clsx("px-2.5 h-7 text-xs border-b-2 -mb-px disabled:opacity-40", tab === k ? "border-accent text-fg" : "border-transparent text-muted hover:text-fg")}>{l}</button>
        ))}
      </div>
      <ErrorText>{err}</ErrorText>
      {tab === "info" && <InfoView layer={layer} ds={cached} />}
      {tab === "stats" && cached && <StatsView ds={cached} />}
      {tab === "style" && (layer.kind === "raster" || layer.kind === "vector") && <StyleEditor key={layer.id} layer={layer} dataset={cached} />}
      {tab === "style" && layer.kind !== "raster" && layer.kind !== "vector" && <Empty>{tr("Bu xizmat qatlami uslubini xarita o'zi boshqaradi.")}</Empty>}
    </div>
  );
}
