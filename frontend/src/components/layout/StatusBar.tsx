"use client";
import { tr } from "@/lib/i18n";
// Status qatori: backend holati, kursor koordinatasi (xarita moduli store.cursor ga yozsa), AOI, qatlamlar, vazifalar.
import clsx from "clsx";
import { ListChecks } from "lucide-react";
import { useApp } from "@/lib/store";
import { area, coord } from "@/lib/format";
import { isActive } from "@/components/jobs/actions";

export function StatusBar() {
  const online = useApp((s) => s.backendOnline);
  const cursor = useApp((s) => s.cursor);
  const settings = useApp((s) => s.settings);
  const aoi = useApp((s) => s.aoi);
  const layers = useApp((s) => s.layers.length);
  const mapMode = useApp((s) => s.mapMode);
  const active = useApp((s) => s.jobs.filter(isActive).length);
  const failed = useApp((s) => s.jobs.filter((j) => j.status === "failed").length);
  const bottomOpen = useApp((s) => s.bottomOpen);
  const set = useApp((s) => s.set);
  return (
    <footer className="h-6 shrink-0 flex items-center gap-3 px-2 border-t border-line bg-panel text-[11px] text-muted">
      <span className="flex items-center gap-1" title={tr("Backend API holati")}>
        <span className={clsx("h-2 w-2 rounded-full", online === null ? "bg-muted" : online ? "bg-ok" : "bg-danger")} />
        {online === null ? tr("Tekshirilmoqda…") : online ? tr("Backend ulangan") : <span className="text-danger">{tr("Backend bilan aloqa yo'q")}</span>}
      </span>
      <span id="rslab-status-slot" className="tabular-nums min-w-[180px]" title={tr("Kursor koordinatasi (EPSG:4326)")}>
        {cursor ? coord(cursor[0], cursor[1], settings.coordFormat) : ""}
      </span>
      <span>{mapMode === "globe" ? tr("Globus") : "2D"}</span>
      <span>AOI: {aoi ? `${aoi.name}${aoi.info ? ` (${area(aoi.info.area_km2, settings.areaUnit)})` : ""}` : "—"}</span>
      <span>{tr("Qatlamlar:")}{" "}{layers}</span>
      <div className="flex-1" />
      <button type="button" onClick={() => set({ bottomOpen: !bottomOpen })} className={clsx("flex items-center gap-1 px-1.5 h-5 rounded hover:bg-hover", bottomOpen && "text-fg")}>
        <ListChecks size={13} />{" "}{tr("Vazifalar")}{active ? <span className="text-accent"> · {active}{" "}{tr("faol")}</span> : ""}{failed ? <span className="text-danger"> · {failed}{" "}{tr("xato")}</span> : ""}
      </button>
    </footer>
  );
}
