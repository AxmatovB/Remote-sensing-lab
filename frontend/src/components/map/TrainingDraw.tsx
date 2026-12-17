"use client";
import { tr } from "@/lib/i18n";
// O'quv namunalarini xaritada chizish va ko'rsatish (MapCanvas bilan bog'lovchi qism).
//  * "ov-training" overlay manbasi: faol to'plam namunalari sinf rangida (poligon — fill/line, nuqta — circle);
//  * chizish: poligon — terra-draw polygon rejimi (AOI chizish bilan bir xil asbob), nuqta — xaritani bosish;
//    tugagan geometriya darhol backend'ga POST qilinadi (/training-sets/{id}/samples), rejim yoqiq qoladi —
//    ketma-ket bir nechta namuna chizish mumkin. Esc yoki "To'xtatish" — rejimdan chiqish.
import type { ExpressionSpecification, GeoJSONSource, LayerSpecification, Map as MlMap, SourceSpecification } from "maplibre-gl";
import { Loader2, Square } from "lucide-react";
import { useApp } from "@/lib/store";
import { trainingOverlay, useTraining } from "@/components/panels/trainingApi";

export const TRAINING_SOURCE = "ov-training";

const POLY: ExpressionSpecification = ["match", ["geometry-type"], ["Polygon", "MultiPolygon"], true, false];
const PTS: ExpressionSpecification = ["match", ["geometry-type"], ["Point", "MultiPoint"], true, false];
const HL: ExpressionSpecification = ["==", ["get", "hl"], 1];

export function trainingSourceSpec(): SourceSpecification {
  return { type: "geojson", data: { type: "FeatureCollection", features: [] } };
}

export function trainingLayerSpecs(): LayerSpecification[] {
  return [
    { id: "ov-training-fill", type: "fill", source: TRAINING_SOURCE, filter: POLY,
      paint: { "fill-color": ["get", "color"], "fill-opacity": ["case", HL, 0.6, 0.38] } },
    { id: "ov-training-line", type: "line", source: TRAINING_SOURCE, filter: POLY,
      paint: { "line-color": ["case", HL, "#facc15", ["get", "color"]], "line-width": ["case", HL, 3.5, 1.8] } },
    { id: "ov-training-pt", type: "circle", source: TRAINING_SOURCE, filter: PTS,
      paint: { "circle-color": ["get", "color"], "circle-radius": ["case", HL, 8, 5.5],
        "circle-stroke-color": ["case", HL, "#facc15", "#ffffff"], "circle-stroke-width": ["case", HL, 3, 1.5] } },
  ];
}

/** Xaritaga obuna: namunalar o'zgarsa overlay yangilanadi, chizish rejimi o'zgarsa `applyTool` chaqiriladi. */
export function bindTrainingToMap(map: MlMap, applyTool: () => void): () => void {
  const push = () => {
    if (!map.isStyleLoaded()) return;
    (map.getSource(TRAINING_SOURCE) as GeoJSONSource | undefined)?.setData(trainingOverlay());
  };
  push();
  const unsubT = useTraining.subscribe((s, p) => {
    if (s.samples !== p.samples || s.showOnMap !== p.showOnMap || s.activeSetId !== p.activeSetId ||
        s.sets !== p.sets || s.highlightId !== p.highlightId) push();
    if (s.draw !== p.draw && map.isStyleLoaded()) applyTool();
  });
  // boshqa xarita asbobi tanlansa (AOI chizish, o'lchash, identify) — namuna chizish to'xtatiladi
  const unsubA = useApp.subscribe((s, p) => {
    if (s.mapTool !== p.mapTool && s.mapTool !== "pan" && useTraining.getState().draw) useTraining.getState().set({ draw: null });
  });
  const onKey = (ev: KeyboardEvent) => {
    const t = ev.target as HTMLElement | null;
    if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
    if (ev.key === "Escape" && useTraining.getState().draw) useTraining.getState().set({ draw: null });
  };
  window.addEventListener("keydown", onKey);
  return () => { unsubT(); unsubA(); window.removeEventListener("keydown", onKey); };
}

/** Joriy namuna chizish rejimi (MapCanvas applyTool/click/finish uchun). */
export const trainingDrawMode = () => useTraining.getState().draw;

/** Chizish paytida xarita tepasidagi ko'rsatma. */
export function TrainingDrawBanner() {
  const draw = useTraining((s) => s.draw);
  const activeClass = useTraining((s) => s.activeClass);
  const saving = useTraining((s) => s.saving);
  const sets = useTraining((s) => s.sets);
  const activeSetId = useTraining((s) => s.activeSetId);
  if (!draw) return null;
  const cls = sets.find((t) => t.id === activeSetId)?.classes.find((c) => c.code === activeClass);
  return (
    <div className="absolute top-2 left-1/2 z-10 -translate-x-1/2 flex items-center gap-2 rounded-md border border-line bg-panel/95 px-2.5 py-1.5 text-xs shadow-lg backdrop-blur-sm max-w-[560px]">
      <span className="inline-block h-3 w-3 shrink-0 rounded-sm border border-white/60" style={{ background: cls?.color ?? "#718096" }} />
      <span className="min-w-0">
        <b>{tr("O'quv namunasi:")}{" "}{cls?.name ?? "—"}</b>{" · "}
        {draw === "polygon"
          ? tr("uchlarni bosing, birinchi nuqtani qayta bosib poligonni yoping.")
          : tr("nuqta qo'yish uchun xaritani bosing.")}
        <span className="text-muted"> {tr("Har chizilgan namuna darhol saqlanadi. Esc — to'xtatish.")}</span>
      </span>
      {saving && <Loader2 size={14} className="animate-spin text-muted shrink-0" aria-label={tr("Saqlanmoqda")} />}
      <button type="button" onClick={() => useTraining.getState().set({ draw: null })}
        className="inline-flex shrink-0 items-center gap-1 rounded border border-line px-1.5 h-6 hover:bg-hover">
        <Square size={11} /> {tr("To'xtatish")}
      </button>
    </div>
  );
}
