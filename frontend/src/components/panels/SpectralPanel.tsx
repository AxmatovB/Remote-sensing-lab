"use client";
import { tr } from "@/lib/i18n";
// Spektral tahlil (Spectral Analysis): xaritada Identify bilan bosilgan piksellarni "pin" qilib (8 tagacha),
// reflectance — to'lqin uzunligi egri chiziqlarini solishtirish. Barcha raqamlar API dan:
//   /datasets/{id}/identify (yuklangan raster) yoki /scenes/{id}/spectrum (hali yuklanmagan sahna).
// Nazariya bloki faqat sifat tavsifi (egri chiziq shakli) — hech qanday tayyor qiymat ko'rsatilmaydi.
import type { EChartsOption } from "echarts";
import { Crosshair, Download, Trash2, X } from "lucide-react";
import { memo, useMemo, useState } from "react";
import { Btn, IconBtn } from "@/components/ui/Button";
import { Chart } from "@/components/ui/Chart";
import { downloadCsv } from "@/components/ui/download";
import { Empty, ErrorText, Spinner } from "@/components/ui/Feedback";
import { errorText } from "@/lib/api";
import { num } from "@/lib/format";
import { useApp } from "@/lib/store";
import { MAX_PINS, spectralAngle, spectraRows, spectrumFromScene, useSpectral, type PinnedSpectrum } from "./spectral";

/** Spektr hududlari (taxminiy chegaralar; faqat o'qishni yengillatish uchun fon). */
const REGIONS: [number, number, string][] = [[400, 700, "VIS"], [700, 1300, "NIR"], [1300, 2400, "SWIR"]];

function SpectraChart({ pins, height }: { pins: PinnedSpectrum[]; height: number }) {
  const option = useMemo<EChartsOption>(() => ({
    grid: { left: 46, right: 12, top: 26, bottom: 34 },
    legend: { top: 0, type: "scroll", textStyle: { fontSize: 10 }, itemHeight: 8 },
    tooltip: {
      trigger: "item",
      formatter: (p) => {
        const q = p as unknown as { seriesName: string; data: [number, number, string] };
        return tr("{0}<br/>{1} · {2} nm<br/>reflectance: <b>{3}</b>", [q.seriesName, q.data[2], num(q.data[0], 1), num(q.data[1], 4)]);
      },
    },
    xAxis: { type: "value", name: tr("λ, nm"), nameLocation: "middle", nameGap: 22, min: 400, max: 2400, axisLabel: { fontSize: 10 }, splitLine: { lineStyle: { opacity: 0.25 } } },
    yAxis: { type: "value", name: "Reflectance", nameTextStyle: { fontSize: 10 }, axisLabel: { fontSize: 10 }, splitLine: { lineStyle: { opacity: 0.25 } } },
    series: pins.map((p, i) => ({
      type: "line" as const,
      name: p.name,
      data: p.points.map((pt) => [pt.nm, pt.value, pt.label]),
      symbolSize: 5,
      lineStyle: { width: 1.6 },
      itemStyle: { color: p.color },
      ...(i === 0 ? {
        markArea: {
          silent: true,
          label: { fontSize: 9, position: "insideTop" as const, color: "#8a94a3" },
          data: REGIONS.map(([a, b, n], k) => [{ xAxis: a, name: n, itemStyle: { color: k === 1 ? "rgba(0,0,0,0)" : "rgba(128,128,128,0.08)" } }, { xAxis: b }]),
        },
        markLine: {
          silent: true, symbol: "none", label: { show: false },
          lineStyle: { type: "dashed" as const, opacity: 0.35, color: "#8a94a3" },
          data: [{ xAxis: 700 }, { xAxis: 1300 }],
        },
      } : {}),
    })),
  }), [pins]);
  return <Chart option={option} height={height} />;
}

const PinRow = memo(function PinRow({ p }: { p: PinnedSpectrum }) {
  const rename = useSpectral((s) => s.rename);
  const remove = useSpectral((s) => s.remove);
  const src = p.source.kind === "dataset" ? tr("Dataset: {0}", [p.source.datasetName]) : tr("Sahna: {0}", [p.source.sceneId]);
  return (
    <li className="flex items-start gap-1.5 py-1 border-b border-line/60">
      <span className="mt-1.5 h-2.5 w-2.5 rounded-full shrink-0" style={{ background: p.color }} aria-hidden />
      <div className="min-w-0 flex-1 space-y-0.5">
        <input className="inp !min-h-[22px] !py-0" value={p.name} maxLength={40} aria-label={tr("Piksel nomi")} title={tr("Nom (masalan: Suv, O'simlik, Beton)")}
          onChange={(e) => rename(p.id, e.target.value)} />
        <div className="text-[10px] text-muted truncate" title={src}>
          {p.demo ? <span className="text-warn font-semibold">{tr("DEMO ·")}{" "}</span> : p.real ? <span className="text-ok font-semibold">{tr("REAL ·")}{" "}</span> : null}
          {src}
        </div>
        <div className="text-[10px] text-muted tabular-nums">
          {p.lat.toFixed(5)}, {p.lon.toFixed(5)} · {p.points.length}{" "}{tr("kanal")}{p.qa ? ` · QA: ${p.qa}` : ""}
        </div>
        {p.skipped.length > 0 && <div className="text-[10px] text-muted" title={tr("Qiymati yo'q (NaN/nodata) yoki to'lqin uzunligi noma'lum kanallar")}>{tr("Chizilmagan:")}{" "}{p.skipped.join(", ")}</div>}
      </div>
      <IconBtn title={tr("\"{0}\" ni olib tashlash", [p.name])} onClick={() => remove(p.id)}><X size={13} /></IconBtn>
    </li>
  );
});

/** Tanlangan (hali yuklanmagan) sahnadan nuqta spektri: GET /scenes/{id}/spectrum. */
function SceneSpectrumForm() {
  const scenes = useApp((s) => s.scenes);
  const selectedSceneId = useApp((s) => s.selectedSceneId);
  const identify = useApp((s) => s.identify);
  const full = useSpectral((s) => s.pins.length >= MAX_PINS);
  const [sceneId, setSceneId] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const sid = sceneId || selectedSceneId || "";
  if (!scenes.length) return <div className="text-[11px] text-muted">{tr("Hali yuklanmagan sahna spektri uchun Ma'lumot manbalari panelida sahna qidiring.")}</div>;
  const run = async () => {
    if (!identify || !sid) return;
    setBusy(true); setErr(null);
    try {
      const r = await spectrumFromScene(sid, identify.lon, identify.lat);
      if (!r.points.length) throw new Error(tr("Bu nuqtada reflectance qiymati topilmadi."));
      useSpectral.getState().add({ ...r, name: undefined });
    } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-1">
      <div className="text-[11px] font-semibold">{tr("Sahnadan (yuklamasdan)")}</div>
      <select className="inp" value={sid} onChange={(e) => setSceneId(e.target.value)} aria-label={tr("Sahna")}>
        <option value="">{tr("— sahna —")}</option>
        {scenes.map((s) => <option key={s.id} value={s.id}>{s.datetime.slice(0, 10)} · {s.platform ?? ""}</option>)}
      </select>
      <div className="flex items-center gap-1.5">
        <span className="text-[10px] text-muted flex-1 tabular-nums">{identify ? tr("Nuqta: {0}, {1}", [identify.lat.toFixed(5), identify.lon.toFixed(5)]) : tr("Avval Identify bilan nuqta bosing")}</span>
        <Btn disabled={!identify || !sid || busy || full} onClick={run} title={tr("Sahnaning asl pikselidan (10/20/60 m) spektrni o'qib pin qilish")}>{busy ? <Spinner size={12} /> : null}{" "}{tr("Olish")}</Btn>
      </div>
      <ErrorText>{err}</ErrorText>
    </div>
  );
}

function SamTable({ pins }: { pins: PinnedSpectrum[] }) {
  const rows = useMemo(() => {
    const out: { a: PinnedSpectrum; b: PinnedSpectrum; r: { deg: number; n: number } | null }[] = [];
    for (let i = 0; i < pins.length; i++) for (let j = i + 1; j < pins.length; j++) out.push({ a: pins[i], b: pins[j], r: spectralAngle(pins[i], pins[j]) });
    return out;
  }, [pins]);
  if (pins.length < 2) return null;
  return (
    <div className="space-y-1">
      <div className="text-[11px] font-semibold" title={tr("Spectral Angle Mapper: α = arccos(a·b / (|a||b|)), umumiy kanallar bo'yicha. Kichik burchak — shakli o'xshash spektrlar (yorqinlikdan qat'i nazar).")}>{tr("Spektral burchak (SAM), °")}</div>
      <table className="tbl">
        <tbody>
          {rows.map(({ a, b, r }) => (
            <tr key={`${a.id}-${b.id}`}>
              <td><span style={{ color: a.color }}>●</span> {a.name} — <span style={{ color: b.color }}>●</span> {b.name}</td>
              <td className="num">{r ? `${r.deg.toFixed(2)}° (${r.n} k.)` : "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Theory() {
  return (
    <div className="space-y-1.5 text-[11px] leading-relaxed">
      <div className="font-semibold">{tr("Tipik spektral imzolar (nazariya)")}</div>
      <p><b>{tr("O'simlik:")}</b> {tr("ko'kda va qizilda xlorofill yutishi (past), yashilda kichik cho'qqi; 700–750 nm da keskin ko'tarilish —")}{" "}<i>{tr("red edge")}</i>{tr("; NIR da yuqori \"plato\" (barg ichki tuzilishi sochadi); SWIR da suv yutishi tufayli pasayish.")}</p>
      <p><b>{tr("Suv:")}</b> {tr("ko'rinadigan diapazonda past (ko'k-yashilda biroz yuqori, loyqa suvda qizil ham oshadi); NIR va SWIR da deyarli to'liq yutiladi.")}</p>
      <p><b>{tr("Ochiq tuproq:")}</b> {tr("to'lqin uzunligi bilan asta-sekin ko'tariladigan egri chiziq; namlik va organik modda butun egri chiziqni pasaytiradi.")}</p>
      <p><b>{tr("Shahar (beton, tom):")}</b> {tr("nisbatan \"tekis\" va yuqori egri chiziq; materialga qarab katta farq — NIR plato yo'q, SWIR ko'pincha NIR dan yuqori (NDBI g'oyasi).")}</p>
      <p className="text-muted">{tr("O'z piksellaringiz egri chiziqlarini shu shakllar bilan solishtiring. Aralash piksellar (mixed pixel) oraliq shakl beradi. Sahna spektri asl piksel o'lchamida (10/20/60 m), dataset spektri esa qayta namunalangan umumiy gridda o'qiladi.")}</p>
    </div>
  );
}

export function SpectralPanel() {
  const pins = useSpectral((s) => s.pins);
  const mapTool = useApp((s) => s.mapTool);
  const [theory, setTheory] = useState(true);
  return (
    <div className="h-full flex min-h-0 text-xs">
      <div className="w-72 shrink-0 border-r border-line flex flex-col min-h-0">
        <div className="flex items-center gap-1 px-2 h-8 border-b border-line">
          <span className="font-semibold flex-1">{tr("Piksellar")}{" "}<span className="text-muted tabular-nums">{pins.length}/{MAX_PINS}</span></span>
          <IconBtn title={mapTool === "identify" ? tr("Identify yoqilgan — xaritada piksel bosing") : tr("Identify asbobini yoqish")} active={mapTool === "identify"}
            onClick={() => useApp.getState().set({ mapTool: "identify" })}><Crosshair size={13} /></IconBtn>
          <IconBtn title={tr("CSV sifatida yuklab olish (barcha pinlar)")} disabled={!pins.length} onClick={() => downloadCsv("spektrlar.csv", spectraRows(pins))}><Download size={13} /></IconBtn>
          <IconBtn title={tr("Barcha pinlarni tozalash")} disabled={!pins.length} onClick={() => useSpectral.getState().clear()}><Trash2 size={13} /></IconBtn>
        </div>
        <div className="flex-1 overflow-auto thin-scroll px-2">
          {pins.length === 0 ? (
            <p className="py-2 text-[11px] text-muted leading-relaxed">{tr("Identify asbobini yoqing, xaritada raster qatlam pikselini bosing va o'ng paneldagi")}{" "}<b>{tr("\"Spektrga qo'shish\"")}</b> {tr("tugmasini bosing. 8 tagacha piksel solishtiriladi.")}</p>
          ) : (
            <ul>{pins.map((p) => <PinRow key={p.id} p={p} />)}</ul>
          )}
          <div className="py-2 border-t border-line mt-1"><SceneSpectrumForm /></div>
        </div>
      </div>
      <div className="flex-1 min-w-0 flex flex-col min-h-0 p-1.5">
        {pins.length ? <SpectraChart pins={pins} height={236} /> : <Empty>{tr("Grafik pin qilingan piksellar spektridan chiziladi (reflectance — markaziy to'lqin uzunligi).")}</Empty>}
      </div>
      <div className={theory ? "w-80 shrink-0 border-l border-line flex flex-col min-h-0" : "shrink-0 border-l border-line"}>
        <div className="flex items-center h-8 px-2 border-b border-line gap-1">
          {theory && <span className="font-semibold flex-1">{tr("Talqin")}</span>}
          <button type="button" className="text-[11px] text-muted hover:text-fg px-1" aria-expanded={theory} onClick={() => setTheory(!theory)} title={theory ? tr("Nazariyani yig'ish") : tr("Nazariya va SAM")}>{theory ? tr("Yig'ish") : "Nazariya"}</button>
        </div>
        {theory && (
          <div className="flex-1 overflow-auto thin-scroll p-2 space-y-3">
            <SamTable pins={pins} />
            <Theory />
          </div>
        )}
      </div>
    </div>
  );
}

export default SpectralPanel;
