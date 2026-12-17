"use client";
import { tr } from "@/lib/i18n";
// Ixcham suzuvchi xarita asboblar paneli. Joylashuvni UI qatlami beradi (masalan absolute top-2 left-2).
import clsx from "clsx";
import type { ReactNode } from "react";
import {
  Hand, Info, Ruler, LandPlot, Pentagon, Square, Circle, PenLine, Globe, Map as MapIcon, Crosshair, Eraser, Layers,
} from "lucide-react";
import { useApp } from "@/lib/store";
import type { MapTool } from "@/lib/types";
import { bboxOf } from "@/lib/geo/bounds";
import { BASEMAPS, NO_BASEMAP, type BasemapId } from "./basemaps";
import { useMapUi } from "./mapState";

function ToolBtn({ title, active, onClick, children, disabled }: { title: string; active?: boolean; onClick: () => void; children: ReactNode; disabled?: boolean }) {
  return (
    <button
      type="button" title={title} aria-label={title} aria-pressed={active} disabled={disabled} onClick={onClick}
      className={clsx(
        "inline-flex h-7 w-7 items-center justify-center rounded text-fg transition-colors disabled:cursor-not-allowed disabled:opacity-40",
        active ? "bg-accent text-accent-fg" : "hover:bg-hover",
      )}
    >
      {children}
    </button>
  );
}

const Sep = ({ vertical }: { vertical: boolean }) => <div className={vertical ? "my-0.5 h-px w-6 bg-line" : "mx-0.5 h-5 w-px bg-line"} />;

export default function MapToolbar({ orientation = "horizontal", className }: { orientation?: "horizontal" | "vertical"; className?: string }) {
  const tool = useApp((s) => s.mapTool);
  const mode = useApp((s) => s.mapMode);
  const aoi = useApp((s) => s.aoi);
  const set = useApp((s) => s.set);
  const zoomTo = useApp((s) => s.zoomTo);
  const basemap = useMapUi((s) => s.basemap);
  const measure = useMapUi((s) => s.measure);
  const setUi = useMapUi((s) => s.set);
  const vertical = orientation === "vertical";

  const pick = (t: MapTool) => set({ mapTool: tool === t && t !== "pan" ? "pan" : t });
  const ic = 15;

  const tools: { t: MapTool; title: string; icon: ReactNode }[][] = [
    [
      { t: "pan", title: tr("Siljitish (Pan)"), icon: <Hand size={ic} /> },
      { t: "identify", title: tr("Identify — piksel/obyekt qiymati"), icon: <Info size={ic} /> },
    ],
    [
      { t: "measure-distance", title: tr("Masofa o'lchash (geodezik)"), icon: <Ruler size={ic} /> },
      { t: "measure-area", title: tr("Maydon va perimetr o'lchash (geodezik)"), icon: <LandPlot size={ic} /> },
    ],
    [
      { t: "draw-polygon", title: tr("AOI: poligon chizish"), icon: <Pentagon size={ic} /> },
      { t: "draw-rectangle", title: tr("AOI: to'rtburchak chizish"), icon: <Square size={ic} /> },
      { t: "draw-circle", title: tr("AOI: doira chizish (radius metrda)"), icon: <Circle size={ic} /> },
      { t: "draw-freehand", title: tr("AOI: erkin chizish (Freehand)"), icon: <PenLine size={ic} /> },
    ],
  ];

  return (
    <div
      role="toolbar" aria-label={tr("Xarita asboblari")}
      className={clsx(
        "inline-flex items-center gap-0.5 rounded-md border border-line bg-panel/95 p-1 shadow-lg backdrop-blur-sm",
        vertical ? "flex-col" : "flex-row",
        className,
      )}
    >
      {tools.map((group, gi) => (
        <div key={gi} className={clsx("flex items-center gap-0.5", vertical ? "flex-col" : "flex-row")}>
          {gi > 0 && <Sep vertical={vertical} />}
          {group.map((b) => (
            <ToolBtn key={b.t} title={b.title} active={tool === b.t} onClick={() => pick(b.t)}>{b.icon}</ToolBtn>
          ))}
        </div>
      ))}
      <ToolBtn title={tr("O'lchashni tozalash")} disabled={!measure} onClick={() => setUi({ measure: null, measureCursor: null })}>
        <Eraser size={ic} />
      </ToolBtn>
      <Sep vertical={vertical} />
      <ToolBtn title={tr("AOI ga yaqinlashtirish")} disabled={!aoi} onClick={() => { const b = aoi && (aoi.info?.bbox ?? bboxOf(aoi.geometry)); if (b) zoomTo(b); }}>
        <Crosshair size={ic} />
      </ToolBtn>
      <ToolBtn
        title={mode === "globe" ? tr("2D xaritaga o'tish (Web Mercator)") : tr("Globus rejimi (Globe)")}
        active={mode === "globe"}
        onClick={() => set({ mapMode: mode === "globe" ? "2d" : "globe" })}
      >
        {mode === "globe" ? <MapIcon size={ic} /> : <Globe size={ic} />}
      </ToolBtn>
      <label className={clsx("flex items-center gap-1 text-[11px] text-muted", vertical ? "flex-col" : "pl-1")} title={tr("Asos xarita (Basemap)")}>
        <Layers size={13} aria-hidden />
        <select
          aria-label={tr("Asos xarita")}
          value={basemap}
          onChange={(e) => setUi({ basemap: e.target.value as BasemapId })}
          className={clsx("h-7 rounded border border-line bg-panel-2 px-1 text-[11px] text-fg outline-none focus:border-accent", vertical ? "w-16" : "w-auto")}
        >
          {BASEMAPS.map((b) => <option key={b.id} value={b.id} title={tr(b.note)}>{vertical ? b.short : tr(b.label)}</option>)}
          <option value={NO_BASEMAP.id} title={tr(NO_BASEMAP.note)}>{vertical ? tr(NO_BASEMAP.short) : tr(NO_BASEMAP.label)}</option>
        </select>
      </label>
    </div>
  );
}
