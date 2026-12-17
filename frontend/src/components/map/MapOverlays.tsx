"use client";
import { tr, trMap } from "@/lib/i18n";
// Xarita ustidagi kichik overlay'lar: kursor koordinatasi (o'nli + DMS), o'lchash natijasi, asbob maslahati.
// Har biri faqat o'ziga kerakli holatga obuna — kursor harakati butun xaritani qayta chizdirmaydi.
import { X } from "lucide-react";
import { useApp } from "@/lib/store";
import { toDMS, formatDistance, formatArea } from "@/lib/geo/format";
import { useMapUi } from "./mapState";
import { computeMeasure } from "./measure";

const HINTS: Record<string, string> = trMap({
  identify: "Identify: piksel/obyekt qiymatini ko'rish uchun xaritani bosing.",
  "measure-distance": "Masofa: nuqtalarni bosing; ikki marta bosish yoki Enter — tugatish; Esc — bekor qilish.",
  "measure-area": "Maydon: uchlarni bosing; ikki marta bosish yoki Enter — tugatish; Esc — bekor qilish.",
  "draw-polygon": "Poligon AOI: uchlarni bosing, birinchi nuqtani yoki oxirgisini qayta bosib yopang. Esc — bekor.",
  "draw-rectangle": "To'rtburchak AOI: bir burchakni bosing, kursorni suring, ikkinchi burchakni bosing.",
  "draw-circle": "Doira AOI: markazni bosing, kursorni suring (radius), yana bosing.",
  "draw-freehand": "Erkin AOI: bosing va kursorni yurgizing, yana bosib yakunlang.",
});

function CursorReadout() {
  const cursor = useMapUi((s) => s.cursor);
  if (!cursor) return null;
  const [lon, lat] = cursor;
  return (
    <div className="pointer-events-none absolute bottom-2 left-1/2 -translate-x-1/2 rounded bg-black/65 px-2 py-1 font-mono text-[11px] leading-tight text-white shadow">
      <span>{lat.toFixed(6)}, {lon.toFixed(6)}</span>
      <span className="ml-2 text-white/70">{toDMS(lat, "lat", 1)} {toDMS(lon, "lon", 1)}</span>
      <span className="ml-2 text-white/50">EPSG:4326</span>
    </div>
  );
}

function MeasureBox() {
  const measure = useMapUi((s) => s.measure);
  const cursor = useMapUi((s) => s.measureCursor);
  const tool = useApp((s) => s.mapTool);
  const set = useMapUi((s) => s.set);
  if (!measure) return null;
  const r = computeMeasure(measure, cursor);
  if (!r) return null;
  const area = r.areaM2 !== null ? formatArea(r.areaM2) : null;
  const active = tool === "measure-distance" || tool === "measure-area";
  return (
    <div className="absolute left-1/2 top-12 -translate-x-1/2 z-10 flex items-start gap-2 rounded border border-line bg-panel/95 px-3 py-1.5 text-xs text-fg shadow-lg">
      <div>
        <div className="text-[10px] uppercase tracking-wide text-muted">
          {measure.kind === "distance" ? tr("Geodezik masofa (WGS84, Vincenty)") : tr("Geodezik maydon (WGS84)")}
          {!measure.finished && active ? tr(" · o'lchanmoqda") : ""}
        </div>
        {measure.kind === "distance" ? (
          <div className="font-mono text-sm">{formatDistance(r.lengthM)} <span className="text-muted text-[11px]">({r.nPoints}{" "}{tr("nuqta)")}</span></div>
        ) : area ? (
          <div className="font-mono text-sm">
            {area.primary} <span className="text-muted text-[11px]">= {area.secondary}</span>
            <div className="text-[11px] text-muted">{tr("Perimetr:")}{" "}{formatDistance(r.perimeterM ?? 0)}</div>
          </div>
        ) : (
          <div className="text-[11px] text-muted">{tr("Kamida 3 ta nuqta qo'ying")}</div>
        )}
      </div>
      <button type="button" title={tr("O'lchashni tozalash")} className="rounded p-0.5 hover:bg-hover"
        onClick={() => set({ measure: null, measureCursor: null })}>
        <X size={14} />
      </button>
    </div>
  );
}

function ToolHint() {
  const tool = useApp((s) => s.mapTool);
  const measure = useMapUi((s) => s.measure);
  const hint = HINTS[tool];
  if (!hint || (measure && (tool === "measure-distance" || tool === "measure-area"))) return null;
  return (
    <div className="pointer-events-none absolute left-1/2 top-12 -translate-x-1/2 z-10 max-w-[90%] rounded bg-black/65 px-2.5 py-1 text-[11px] text-white shadow">
      {hint}
    </div>
  );
}

export function MapOverlays() {
  return (
    <>
      <ToolHint />
      <MeasureBox />
      <CursorReadout />
    </>
  );
}
