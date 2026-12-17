"use client";
import { tr } from "@/lib/i18n";
// Interaktiv elektromagnit spektr: λ = 0.3–15 µm. f = c/λ, E = hc/λ (SI 2019 aniq konstantalari).
// Sentinel-2 va Landsat 8/9 kanallari /reference/satellites ma'lumotidan chiziladi.
import { useMemo, useState } from "react";
import { bandRangeUm, type RefBand, type RefSatellite } from "./refdata";

interface Row { label: string; bands: { b: RefBand; r: [number, number] }[] }

// SI (2019) bo'yicha aniq qiymatlar — BIPM SI Brochure, 9-nashr.
const C = 299_792_458;            // m/s, yorug'lik tezligi
const H = 6.626_070_15e-34;       // J·s, Planck doimiysi
const E_CHARGE = 1.602_176_634e-19; // C, elementar zaryad (1 eV = e J)

const MIN = 0.3, MAX = 15;
const toT = (um: number) => Math.log(um / MIN) / Math.log(MAX / MIN);
const fromT = (t: number) => MIN * Math.pow(MAX / MIN, t);

// Spektr hududlari (taxminiy chegaralar; adabiyotda biroz farq qiladi)
const REGIONS: { from: number; to: number; name: string; color: string }[] = [
  { from: 0.3, to: 0.4, name: "UV (ultrabinafsha)", color: "#7c5ca8" },
  { from: 0.4, to: 0.7, name: "Ko'rinadigan (VIS)", color: "url(#vis)" },
  { from: 0.7, to: 1.3, name: "NIR (yaqin IQ)", color: "#b5655a" },
  { from: 1.3, to: 3, name: "SWIR (qisqa to'lqinli IQ)", color: "#9a7a52" },
  { from: 3, to: 8, name: "MWIR (o'rta IQ)", color: "#7d6f63" },
  { from: 8, to: 15, name: "TIR / LWIR (termal IQ)", color: "#5f6670" },
];

function fmtSci(v: number, unit: string, digits = 4) {
  const e = Math.floor(Math.log10(Math.abs(v)));
  const m = v / Math.pow(10, e);
  return <span>{m.toFixed(digits)} × 10<sup>{e}</sup> {unit}</span>;
}

export function SpectrumWidget({ satellites }: { satellites: RefSatellite[] }) {
  const [um, setUm] = useState(0.665);
  const lambdaM = um * 1e-6;
  const f = C / lambdaM;
  const E = (H * C) / lambdaM;
  const eV = E / E_CHARGE;
  const region = REGIONS.find((r) => um >= r.from && um < r.to) ?? REGIONS[REGIONS.length - 1];

  const rows = useMemo<Row[]>(() => {
    const mk = (label: string, sat?: RefSatellite): Row[] => sat ? [{
      label,
      bands: (sat.bands ?? []).flatMap((b) => { const r = bandRangeUm(b); return r ? [{ b, r }] : []; }),
    }] : [];
    return [
      ...mk(tr("Sentinel-2 MSI"), satellites.find((s) => s.key === "sentinel-2")),
      ...mk(tr("Landsat 8/9 OLI/TIRS"), satellites.find((s) => s.key === "landsat-8") ?? satellites.find((s) => s.key === "landsat-9")),
    ];
  }, [satellites]);

  const hits = rows.flatMap((row) => row.bands.filter(({ r }) => um >= r[0] && um <= r[1]).map(({ b }) => `${row.label}: ${b.id}${b.name ? ` (${b.name})` : ""}`));

  const W = 1000, PAD = 110, ROW = 26;
  const x = (v: number) => PAD + toT(v) * (W - PAD - 10);
  const ticks = [0.3, 0.4, 0.5, 0.7, 1, 1.5, 2, 3, 5, 8, 10, 15];
  const svgH = 34 + rows.length * ROW + 24;

  return (
    <div className="space-y-3">
      <div className="grid md:grid-cols-[1fr_320px] gap-4 items-start">
        <div className="space-y-2">
          <label className="block text-xs">
            <span className="lbl">{tr("To'lqin uzunligi λ (µm) — logarifmik shkala")}</span>
            <input type="range" min={0} max={1000} step={1} value={Math.round(toT(um) * 1000)} onChange={(e) => setUm(Number(fromT(Number(e.target.value) / 1000).toPrecision(4)))} className="w-full" aria-label={tr("To'lqin uzunligi")} />
          </label>
          <div className="flex items-center gap-2 text-xs">
            <input type="number" className="inp !w-28" min={MIN} max={MAX} step={0.001} value={um} onChange={(e) => { const v = Number(e.target.value); if (v >= MIN && v <= MAX) setUm(v); }} />
            <span>µm = {(um * 1000).toFixed(1)} nm</span>
          </div>
        </div>
        <table className="tbl">
          <tbody>
            <tr><th className="!bg-transparent w-40">{tr("Hudud")}</th><td>{tr(region.name)}</td></tr>
            <tr><th className="!bg-transparent">{tr("Chastota f = c/λ")}</th><td>{fmtSci(f, "Hz")} <span className="text-muted">({(f / 1e12).toFixed(3)} THz)</span></td></tr>
            <tr><th className="!bg-transparent">{tr("Foton energiyasi E = hc/λ")}</th><td>{fmtSci(E, "J")}<br />{eV.toFixed(4)} eV</td></tr>
            <tr><th className="!bg-transparent">{tr("Shu λ ni qamraydigan kanallar")}</th><td>{hits.length ? hits.map((h) => <div key={h}>{h}</div>) : <span className="text-muted">{tr("yo'q")}</span>}</td></tr>
          </tbody>
        </table>
      </div>
      <svg viewBox={`0 0 ${W} ${svgH}`} className="w-full border border-line rounded bg-panel-2" role="img" aria-label={tr("Elektromagnit spektr va sun'iy yo'ldosh kanallari")}>
        <defs>
          <linearGradient id="vis" x1="0" x2="1">
            {[["0%", "#7f00ff"], ["17%", "#0040ff"], ["33%", "#00b0ff"], ["50%", "#00d000"], ["67%", "#ffe000"], ["83%", "#ff8000"], ["100%", "#ff0000"]].map(([o, c]) => <stop key={o} offset={o} stopColor={c} />)}
          </linearGradient>
        </defs>
        <text x={8} y={22} fontSize={12} fill="currentColor">{tr("Spektr")}</text>
        {REGIONS.map((r) => (
          <g key={r.name}>
            <rect x={x(r.from)} y={10} width={x(r.to) - x(r.from)} height={18} fill={r.color} opacity={0.85}><title>{tr(r.name)}</title></rect>
          </g>
        ))}
        {rows.map((row, i) => {
          const y = 34 + i * ROW;
          return (
            <g key={row.label}>
              <text x={8} y={y + 15} fontSize={11} fill="currentColor">{row.label}</text>
              <line x1={PAD} x2={W - 10} y1={y + 11} y2={y + 11} stroke="currentColor" opacity={0.15} />
              {row.bands.map(({ b, r }) => {
                const on = um >= r[0] && um <= r[1];
                const w = Math.max(2, x(r[1]) - x(r[0]));
                return (
                  <g key={b.id}>
                    <rect x={x(r[0])} y={y + 3} width={w} height={16} rx={2} fill={on ? "#e5a11a" : "#4f86c6"} opacity={on ? 1 : 0.75}>
                      <title>{`${b.id} ${b.name ?? ""}: ${r[0].toFixed(3)}–${r[1].toFixed(3)} µm${b.res_m ? `, ${b.res_m} m` : ""}`}</title>
                    </rect>
                    {w > 16 && <text x={x(r[0]) + w / 2} y={y + 15} fontSize={9} textAnchor="middle" fill="#fff">{b.id}</text>}
                  </g>
                );
              })}
            </g>
          );
        })}
        {ticks.map((t) => (
          <g key={t}>
            <line x1={x(t)} x2={x(t)} y1={svgH - 22} y2={svgH - 17} stroke="currentColor" opacity={0.5} />
            <text x={x(t)} y={svgH - 6} fontSize={10} textAnchor="middle" fill="currentColor" opacity={0.7}>{t}</text>
          </g>
        ))}
        <line x1={x(um)} x2={x(um)} y1={6} y2={svgH - 18} stroke="#e5484d" strokeWidth={2} />
      </svg>
      <p className="text-[11px] text-muted">
        {tr("Konstantalar (SI, 2019, aniq): c = 299 792 458 m/s, h = 6.626 070 15 × 10⁻³⁴ J·s, 1 eV = 1.602 176 634 × 10⁻¹⁹ J. Hudud chegaralari taxminiy (manbaga qarab farq qiladi). Kanal diapazonlari: Sentinel-2 — markaz ± kenglik/2 (ESA, S2A SRF), Landsat — USGS rasmiy diapazonlari.")}
      </p>
    </div>
  );
}
