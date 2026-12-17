"use client";
import { tr } from "@/lib/i18n";
// Qatlamlar paneli (QGIS Layers): ro'yxat chizish tartibida (yuqorida = xaritada ustda).
import clsx from "clsx";
import { ArrowDown, ArrowUp, Crosshair, FilePlus2, GripVertical, Hexagon, Image as ImageIcon, MapPin, SlidersHorizontal, Trash2 } from "lucide-react";
import { useRef, useState } from "react";
import { IconBtn } from "@/components/ui/Button";
import { Empty, Spinner } from "@/components/ui/Feedback";
import { PanelHeader } from "@/components/ui/Section";
import { ProvenanceBadge } from "@/components/ui/Badge";
import { api, errorText } from "@/lib/api";
import { useApp } from "@/lib/store";
import type { MapLayer } from "@/lib/types";
import { addDatasetToMap } from "@/components/jobs/actions";

const ACCEPT = ".tif,.tiff,.geotiff,.geojson,.json,.kml";

function KindIcon({ l }: { l: MapLayer }) {
  if (l.kind === "raster") return <ImageIcon size={13} className="text-muted shrink-0" />;
  if (l.kind === "scene-footprints" || l.kind === "aoi" || l.kind === "boundary") return <MapPin size={13} className="text-muted shrink-0" />;
  return <Hexagon size={13} className="text-muted shrink-0" />;
}

function LayerRow({ l, index, count, onDragStart, onDrop }: { l: MapLayer; index: number; count: number; onDragStart: () => void; onDrop: () => void }) {
  const selected = useApp((s) => s.selectedLayerId === l.id);
  const rp = useApp((s) => s.rightPanel);
  const st = useApp.getState;
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(l.name);
  const [over, setOver] = useState(false);
  const prov = (l.meta?.provenance ?? null) as { real?: boolean; demo?: boolean } | null;

  const commitName = async () => {
    setEditing(false);
    const n = name.trim();
    if (!n || n === l.name) { setName(l.name); return; }
    st().updateLayer(l.id, { name: n });
    if (l.datasetId) {
      try { const d = await api.patchDataset(l.datasetId, { name: n }); st().upsertDataset(d); }
      catch (e) { st().toast("error", tr("Nomni serverda saqlab bo'lmadi: {0}", [errorText(e)])); }
    }
  };

  return (
    <div
      draggable={!editing}
      onDragStart={(e) => { e.dataTransfer.effectAllowed = "move"; onDragStart(); }}
      onDragOver={(e) => { e.preventDefault(); setOver(true); }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); setOver(false); onDrop(); }}
      onClick={() => st().set({ selectedLayerId: l.id })}
      className={clsx("group flex items-center gap-1 px-1 h-8 border-b border-line/60 cursor-default",
        selected ? "bg-accent/10" : "hover:bg-hover", over && "border-t-2 border-t-accent")}
    >
      <GripVertical size={12} className="text-muted/60 cursor-grab shrink-0" />
      <input type="checkbox" checked={l.visible} title={tr("Ko'rinish")} onClick={(e) => e.stopPropagation()}
        onChange={(e) => st().updateLayer(l.id, { visible: e.target.checked })} />
      <KindIcon l={l} />
      <div className="flex-1 min-w-0" onDoubleClick={() => { setName(l.name); setEditing(true); }} title={tr("Nomini o'zgartirish uchun ikki marta bosing")}>
        {editing ? (
          <input autoFocus className="inp !h-6 !min-h-0" value={name} onChange={(e) => setName(e.target.value)} onBlur={commitName}
            onKeyDown={(e) => { if (e.key === "Enter") commitName(); if (e.key === "Escape") { setEditing(false); setName(l.name); } }} />
        ) : (
          <div className="flex items-center gap-1 min-w-0">
            <span className={clsx("truncate text-xs", !l.visible && "text-muted")}>{l.name}</span>
            {prov && <ProvenanceBadge provenance={prov} />}
          </div>
        )}
      </div>
      <div className={clsx("flex items-center", selected ? "flex" : "hidden group-hover:flex")}>
        <IconBtn title={tr("Yuqoriga")} disabled={index === count - 1} onClick={(e) => { e.stopPropagation(); st().moveLayer(l.id, "up"); }}><ArrowUp size={13} /></IconBtn>
        <IconBtn title={tr("Pastga")} disabled={index === 0} onClick={(e) => { e.stopPropagation(); st().moveLayer(l.id, "down"); }}><ArrowDown size={13} /></IconBtn>
        <IconBtn title={tr("Qatlamga yaqinlashish (Zoom to layer)")} disabled={!l.bounds} onClick={(e) => { e.stopPropagation(); if (l.bounds) st().zoomTo(l.bounds); }}><Crosshair size={13} /></IconBtn>
        <IconBtn title={tr("Xususiyatlar (Properties)")} active={rp?.kind === "layer" && rp.layerId === l.id}
          onClick={(e) => { e.stopPropagation(); st().set({ selectedLayerId: l.id, rightPanel: { kind: "layer", layerId: l.id } }); }}><SlidersHorizontal size={13} /></IconBtn>
        <IconBtn title={tr("Xaritadan olib tashlash")} onClick={(e) => {
          e.stopPropagation();
          st().removeLayer(l.id);
          const r = st().rightPanel;
          if (r?.kind === "layer" && r.layerId === l.id) st().set({ rightPanel: null });
        }}><Trash2 size={13} /></IconBtn>
      </div>
    </div>
  );
}

function OpacityRow({ l }: { l: MapLayer }) {
  return (
    <div className="flex items-center gap-2 px-2 py-1.5 border-b border-line text-xs">
      <span className="text-muted w-20 truncate" title={l.name}>{tr("Shaffoflik")}</span>
      <input type="range" min={0} max={1} step={0.05} value={l.opacity} className="flex-1"
        onPointerDown={() => useApp.getState().pushHistory()}
        onChange={(e) => useApp.getState().updateLayerSilent(l.id, { opacity: Number(e.target.value) })} />
      <span className="w-9 text-right tabular-nums">{Math.round(l.opacity * 100)}%</span>
    </div>
  );
}

export function LayersPanel() {
  const layers = useApp((s) => s.layers);
  const selectedId = useApp((s) => s.selectedLayerId);
  const projectId = useApp((s) => s.projectId);
  const fileRef = useRef<HTMLInputElement>(null);
  const dragId = useRef<string | null>(null);
  const [uploading, setUploading] = useState<string | null>(null);
  const selected = layers.find((l) => l.id === selectedId);
  const ordered = [...layers].reverse();   // ro'yxat: yuqori = xaritada ustda

  const upload = async (files: FileList | null) => {
    if (!files?.length) return;
    for (const f of Array.from(files)) {
      setUploading(f.name);
      try {
        const d = await api.upload(f, projectId);
        addDatasetToMap(d, true);
        useApp.getState().toast("success", tr("Yuklandi: {0}", [d.name]));
      } catch (e) {
        useApp.getState().toast("error", `${f.name}: ${errorText(e)}`);
      }
    }
    setUploading(null);
    if (fileRef.current) fileRef.current.value = "";
  };

  return (
    <div className="flex flex-col h-full">
      <PanelHeader title={tr("Qatlamlar (Layers)")}>
        {uploading && <span className="flex items-center gap-1 text-[10px] text-muted mr-1"><Spinner size={12} />{uploading}</span>}
        <IconBtn title={tr("Fayldan qatlam qo'shish (GeoTIFF/COG, GeoJSON, KML)")} onClick={() => fileRef.current?.click()}><FilePlus2 size={14} /></IconBtn>
        <input ref={fileRef} type="file" accept={ACCEPT} multiple hidden onChange={(e) => upload(e.target.files)} />
      </PanelHeader>
      {selected && <OpacityRow l={selected} />}
      <div className="flex-1 overflow-auto thin-scroll"
        onDragOver={(e) => { if (e.dataTransfer.types.includes("Files")) e.preventDefault(); }}
        onDrop={(e) => { if (e.dataTransfer.files.length) { e.preventDefault(); upload(e.dataTransfer.files); } }}>
        {ordered.length === 0 ? (
          <Empty>
            {tr("Xaritada qatlam yo'q.")}<br />{tr("Ma'lumot manbalaridan sahna yuklang, Browser'dan dataset qo'shing yoki faylni shu yerga tashlang (GeoTIFF, GeoJSON, KML).")}
          </Empty>
        ) : ordered.map((l) => {
          const index = layers.indexOf(l);
          return (
            <LayerRow key={l.id} l={l} index={index} count={layers.length}
              onDragStart={() => { dragId.current = l.id; }}
              onDrop={() => {
                const from = dragId.current ? layers.findIndex((x) => x.id === dragId.current) : -1;
                // ro'yxatda nishon ustiga tashlanadi => xaritada nishondan yuqorida
                if (from >= 0 && dragId.current !== l.id) useApp.getState().reorderLayer(dragId.current!, from < index ? index : index + 1);
                dragId.current = null;
              }} />
          );
        })}
      </div>
    </div>
  );
}
