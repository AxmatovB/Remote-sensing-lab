"use client";
import { tr } from "@/lib/i18n";
// "Real loyihalar" bo'limi: har bir loyiha — o'rganish hududi (aniq koordinatali taxminiy to'rtburchak),
// qidiruv filtrlari, pipeline shabloni va nazorat savollari. Tayyor natija yo'q: tugma ish stantsiyasini
// shu sozlamalar bilan ochadi, hisob-kitobni foydalanuvchi o'zi ishga tushiradi.
import { ExternalLink } from "lucide-react";
import Link from "next/link";
import { useMemo } from "react";
import { measurePolygonGeometry } from "@/lib/geo/geodesy";
import { bboxToPolygon } from "@/lib/geo/bounds";
import { utmEpsg } from "@/lib/geo/utm";
import { projectHref } from "@/lib/projects";
import { PROJECTS, type RealProject } from "./projectData";

function ProjectCard({ p }: { p: RealProject }) {
  // Maydon — brauzerda geodezik (WGS84 ellipsoidi bo'yicha) hisoblanadi, o'zgarmas raqam emas
  const geo = useMemo(() => {
    const { areaM2 } = measurePolygonGeometry(bboxToPolygon(p.bbox));
    const cx = (p.bbox[0] + p.bbox[2]) / 2, cy = (p.bbox[1] + p.bbox[3]) / 2;
    const km2 = areaM2 / 1e6;
    return { km2, px: (km2 * 1e6) / (p.resolution * p.resolution), epsg: utmEpsg(cx, cy) };
  }, [p]);
  const chain = tr("data.acquire → raster.cloudmask → indices.{0} → classify.threshold → stats.class_area", [p.index]);
  return (
    <article id={`loyiha-${p.id}`} className="border border-line rounded bg-panel p-3 space-y-2.5 text-xs scroll-mt-14 target:border-accent">
      <div className="flex flex-wrap items-start gap-2">
        <div className="flex-1 min-w-56">
          <h3 className="text-sm font-semibold">{p.title}</h3>
          <div className="text-muted">{p.short}</div>
        </div>
        <Link href={projectHref(p.id)} className="inline-flex items-center gap-1 h-7 px-2.5 rounded bg-accent text-accent-fg font-medium hover:opacity-90">
          {tr("Ish stantsiyasida boshlash")}{" "}<ExternalLink size={12} />
        </Link>
      </div>
      <p><span className="text-muted">{tr("Maqsad:")}</span> {p.goal}</p>
      <div className="grid md:grid-cols-2 gap-3">
        <table className="tbl">
          <tbody>
            <tr><th className="!bg-transparent w-36">{tr("O'rganish hududi")}</th><td>{p.aoiNote}</td></tr>
            <tr><th className="!bg-transparent">{tr("BBox (EPSG:4326)")}</th><td className="font-mono">{p.bbox.join(", ")}</td></tr>
            <tr><th className="!bg-transparent">{tr("Geodezik maydon")}</th><td className="tabular-nums">≈ {geo.km2.toFixed(0)} {tr("km² ·")}{" "}{p.resolution} {tr("m da ≈")}{" "}{(geo.px / 1e6).toFixed(1)} {tr("mln piksel")}</td></tr>
            <tr><th className="!bg-transparent">{tr("Tavsiya etilgan CRS")}</th><td>{geo.epsg} (UTM)</td></tr>
          </tbody>
        </table>
        <table className="tbl">
          <tbody>
            <tr><th className="!bg-transparent w-36">{tr("To'plam")}</th><td className="font-mono">{p.collection}{tr(", bulut ≤")}{" "}{p.maxCloud}%</td></tr>
            {p.periods.map((d) => (
              <tr key={d.key}><th className="!bg-transparent">{d.key}{" "}{tr("davr")}</th><td>{d.label}: <span className="font-mono">{d.start} … {d.end}</span></td></tr>
            ))}
            <tr><th className="!bg-transparent">{tr("Indeks va chegara")}</th><td><span className="font-mono">{p.index.toUpperCase()}</span>{p.threshold.breaks ? tr(", breaks = {0}", [p.threshold.breaks]) : tr(", standart talqin oraliqlari")}</td></tr>
          </tbody>
        </table>
      </div>
      <div className="space-y-1">
        <div><span className="text-muted">{tr("Pipeline shabloni (A va B davr uchun):")}</span> <span className="font-mono">{chain}</span>{tr("; o'zgarish:")}{" "}<span className="font-mono">change.index_difference</span>, <span className="font-mono">change.landcover</span>.</div>
        <div><span className="text-muted">{tr("Ma'lumot mavjudligi:")}</span> {p.availability}</div>
        <div><span className="text-muted">{tr("Chegara haqida:")}</span> {p.threshold.note}</div>
      </div>
      <ul className="list-disc pl-5 space-y-0.5">{p.cautions.map((c) => <li key={c}>{c}</li>)}</ul>
      <div className="flex flex-wrap items-center gap-1">
        <span className="text-muted">{tr("Nazariya:")}</span>
        {p.theory.map((t) => <a key={t.id} href={`#${t.id}`} className="px-1.5 h-5 inline-flex items-center rounded border border-line hover:border-accent hover:text-accent">{t.label}</a>)}
      </div>
      <div className="space-y-1">
        <div className="font-semibold text-[11px] uppercase tracking-wide text-muted">{tr("Tushunishni tekshirish")}</div>
        {p.questions.map((q, i) => (
          <details key={i} className="border border-line rounded">
            <summary className="cursor-pointer px-2 py-1.5 hover:bg-hover rounded"><span className="text-muted mr-1">{i + 1}.</span>{q.q}</summary>
            <div className="px-2 pb-2 pt-0.5 leading-relaxed"><span className="text-muted">{tr("Javob:")}{" "}</span>{q.a}</div>
          </details>
        ))}
      </div>
    </article>
  );
}

export function RealProjects() {
  return (
    <div className="space-y-3">
      {PROJECTS.map((p) => <ProjectCard key={p.id} p={p} />)}
    </div>
  );
}

export default RealProjects;
