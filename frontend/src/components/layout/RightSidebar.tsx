"use client";
import { tr, trMap } from "@/lib/i18n";
import dynamic from "next/dynamic";
import { X } from "lucide-react";
import { IconBtn } from "@/components/ui/Button";
import { AoiInfoPanel } from "@/components/panels/AoiInfoPanel";
import { LayerProperties } from "@/components/panels/LayerProperties";
import { SceneDetails } from "@/components/panels/SceneDetails";
import { ToolPanel } from "@/components/toolbox/ToolPanel";
import { JobPanel } from "@/components/jobs/JobView";
import { useApp } from "@/lib/store";

const IdentifyPanel = dynamic(() => import("@/components/map/IdentifyPanel"), { ssr: false });

const TITLES: Record<string, string> = trMap({
  layer: "Qatlam xususiyatlari",
  tool: "Algoritm",
  scene: "Sahna (Scene)",
  aoi: "AOI ma'lumoti",
  identify: "Piksel qiymatlari (Identify)",
  job: "Vazifa (Job)",
});

export function RightSidebar() {
  const rp = useApp((s) => s.rightPanel);
  if (!rp) return null;
  return (
    <aside className="w-[360px] shrink-0 border-l border-line bg-panel flex flex-col min-h-0">
      <div className="flex items-center justify-between h-8 px-2 border-b border-line shrink-0">
        <div className="text-xs font-semibold uppercase tracking-wide text-muted">{TITLES[rp.kind] ?? ""}</div>
        <IconBtn title={tr("Yopish")} onClick={() => useApp.getState().set({ rightPanel: null })}><X size={14} /></IconBtn>
      </div>
      <div className="flex-1 overflow-auto thin-scroll p-2.5">
        {rp.kind === "layer" && <LayerProperties key={rp.layerId} layerId={rp.layerId} />}
        {rp.kind === "tool" && <ToolPanel key={rp.toolId} toolId={rp.toolId} />}
        {rp.kind === "scene" && <SceneDetails key={rp.sceneId} sceneId={rp.sceneId} />}
        {rp.kind === "aoi" && <AoiInfoPanel />}
        {rp.kind === "identify" && <IdentifyPanel />}
        {rp.kind === "job" && <JobPanel key={rp.jobId} jobId={rp.jobId} />}
      </div>
    </aside>
  );
}
