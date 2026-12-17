"use client";
import { tr } from "@/lib/i18n";
// Asosiy ish stantsiyasi: yuqori panel, chap panel, markazda xarita, o'ng kontekst paneli, pastki vazifalar paneli, status qatori.
import dynamic from "next/dynamic";
import { useApp } from "@/lib/store";
import { Toasts } from "@/components/ui/Toasts";
import { JobPoller } from "@/components/jobs/JobPoller";
import { LabGuide } from "@/components/learn/LabGuide";
import { AppEffects } from "./AppEffects";
import { BottomPanel } from "./BottomPanel";
import { Dialogs } from "./Dialogs";
import { LeftSidebar } from "./LeftSidebar";
import { RightSidebar } from "./RightSidebar";
import { StatusBar } from "./StatusBar";
import { TopBar } from "./TopBar";

const MapCanvas = dynamic(() => import("@/components/map/MapCanvas"), { ssr: false, loading: () => <div className="h-full w-full flex items-center justify-center text-xs text-muted">{tr("Xarita yuklanmoqda…")}</div> });
const MapToolbar = dynamic(() => import("@/components/map/MapToolbar"), { ssr: false });
const PipelineEditor = dynamic(() => import("@/components/pipeline/PipelineEditor"), { ssr: false });
const ProjectGuide = dynamic(() => import("@/components/learn/ProjectGuide"), { ssr: false });

export function Workstation() {
  const pipelineOpen = useApp((s) => s.pipelineEditor.open);
  return (
    <div className="h-screen w-screen flex flex-col overflow-hidden bg-bg text-fg">
      <AppEffects />
      <JobPoller />
      <TopBar />
      <div className="flex-1 flex min-h-0">
        <LeftSidebar />
        <div className="flex-1 flex flex-col min-w-0 min-h-0">
          <main className="relative flex-1 min-h-0" aria-label={tr("Xarita")}>
            <div className="absolute inset-0"><MapCanvas /></div>
            <div className="absolute top-2 left-2 z-10 pointer-events-none [&>*]:pointer-events-auto"><MapToolbar /></div>
            <LabGuide />{/* /?lab=N&step=K&tool=… — laboratoriya yo'riqnomasi */}
            <ProjectGuide />{/* /?project=<id> — real loyiha yo'riqnomasi */}
            {pipelineOpen && <PipelineEditor />}
          </main>
          <BottomPanel />
        </div>
        <RightSidebar />
      </div>
      <StatusBar />
      <Dialogs />
      <Toasts />
    </div>
  );
}
