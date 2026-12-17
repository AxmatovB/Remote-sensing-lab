"use client";
import { tr } from "@/lib/i18n";
import clsx from "clsx";
import dynamic from "next/dynamic";
import { Database, FolderKanban, GitBranch, Layers, MapPinned, Satellite, Shapes, Wrench } from "lucide-react";
import { BrowserPanel } from "@/components/panels/BrowserPanel";
import { DataSourcesPanel } from "@/components/panels/DataSourcesPanel";
import { LayersPanel } from "@/components/panels/LayersPanel";
import { ProjectsPanel } from "@/components/panels/ProjectsPanel";
import { TrainingPanel } from "@/components/panels/TrainingPanel";
import { PipelinePanel } from "@/components/pipeline/PipelinePanel";
import { ToolboxPanel } from "@/components/toolbox/ToolboxPanel";
import { PanelHeader } from "@/components/ui/Section";
import { useApp, type LeftPanel } from "@/lib/store";

const AoiManager = dynamic(() => import("@/components/map/AoiManager"), { ssr: false });

const ITEMS: { key: Exclude<LeftPanel, null>; label: string; icon: React.ReactNode; title?: string }[] = [
  { key: "browser", label: "Browser", icon: <Database size={17} /> },
  { key: "sources", label: "Manbalar", icon: <Satellite size={17} /> },
  { key: "layers", label: "Qatlamlar", icon: <Layers size={17} /> },
  { key: "toolbox", label: "Toolbox", icon: <Wrench size={17} /> },
  { key: "aoi", label: "AOI", icon: <MapPinned size={17} /> },
  { key: "training", label: "Namunalar", title: "O'quv namunalari (training samples)", icon: <Shapes size={17} /> },
  { key: "projects", label: "Loyihalar", icon: <FolderKanban size={17} /> },
  { key: "pipeline", label: "Pipeline", icon: <GitBranch size={17} /> },
];

function PanelBody({ p }: { p: Exclude<LeftPanel, null> }) {
  switch (p) {
    case "browser": return <BrowserPanel />;
    case "sources": return <DataSourcesPanel />;
    case "layers": return <LayersPanel />;
    case "toolbox": return <ToolboxPanel />;
    case "projects": return <ProjectsPanel />;
    case "pipeline": return <PipelinePanel />;
    case "training": return <TrainingPanel />;
    case "aoi": return (
      <div className="flex flex-col h-full">
        <PanelHeader title={tr("AOI Manager")} />
        <div className="flex-1 overflow-auto thin-scroll"><AoiManager /></div>
      </div>
    );
  }
}

export function LeftSidebar() {
  const left = useApp((s) => s.leftPanel);
  const set = useApp((s) => s.set);
  const layerCount = useApp((s) => s.layers.length);
  const hasAoi = useApp((s) => !!s.aoi);
  return (
    <div className="flex h-full shrink-0">
      <nav className="w-14 flex flex-col items-stretch gap-0.5 py-1 border-r border-line bg-panel" aria-label={tr("Panellar")}>
        {ITEMS.map((it) => (
          <button key={it.key} type="button" title={tr(it.title ?? it.label)} onClick={() => set({ leftPanel: left === it.key ? null : it.key })}
            className={clsx("relative flex flex-col items-center gap-0.5 py-1.5 mx-1 rounded text-[9.5px] leading-none",
              left === it.key ? "bg-accent/15 text-accent" : "text-muted hover:text-fg hover:bg-hover")}>
            {it.icon}
            <span className="truncate max-w-full">{tr(it.label)}</span>
            {it.key === "layers" && layerCount > 0 && <span className="absolute top-0.5 right-1 text-[9px] text-muted">{layerCount}</span>}
            {it.key === "aoi" && hasAoi && <span className="absolute top-1 right-1.5 h-1.5 w-1.5 rounded-full bg-ok" />}
          </button>
        ))}
      </nav>
      {left && (
        <aside className="w-[300px] border-r border-line bg-panel h-full min-h-0 overflow-hidden">
          <PanelBody p={left} />
        </aside>
      )}
    </div>
  );
}
