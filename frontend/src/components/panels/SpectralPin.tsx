"use client";
import { tr } from "@/lib/i18n";
// Identify panelidagi "Spektrga qo'shish" tugmalari (Spektral tahlil uchun pin).
import { Pin } from "lucide-react";
import { useState } from "react";
import { errorText } from "@/lib/api";
import { useApp } from "@/lib/store";
import { MAX_PINS, spectrumFromIdentify, spectrumFromScene, useSpectral, type PinInput } from "./spectral";

function openSpectralTab() {
  useApp.getState().set({ bottomOpen: true, bottomTab: "spectral" });
}

function usePin() {
  const full = useSpectral((s) => s.pins.length >= MAX_PINS);
  const [busy, setBusy] = useState(false);
  const run = async (fn: () => Promise<PinInput>) => {
    setBusy(true);
    try {
      const r = await fn();
      if (!r.points.length) { useApp.getState().toast("error", tr("Bu nuqtada chiziladigan reflectance kanali topilmadi (qiymat yo'q yoki to'lqin uzunligi noma'lum).")); return; }
      if (!useSpectral.getState().add(r)) { useApp.getState().toast("error", tr("Ko'pi bilan {0} ta piksel solishtiriladi — avval birini olib tashlang.", [MAX_PINS])); return; }
      openSpectralTab();
    } catch (e) {
      useApp.getState().toast("error", tr("Spektrni olib bo'lmadi: {0}", [errorText(e)]));
    } finally { setBusy(false); }
  };
  return { full, busy, run };
}

const cls = "inline-flex items-center gap-1 h-6 px-2 rounded border border-line bg-panel-2 hover:bg-hover text-[11px] disabled:opacity-50 disabled:cursor-not-allowed";

/** Yuklangan raster dataset qiymatlaridan (identify javobi) spektr pin qilish. */
export function PinDatasetButton({ datasetId, values, lon, lat }: { datasetId: string; values: Record<string, number | string | null>; lon: number; lat: number }) {
  const { full, busy, run } = usePin();
  return (
    <button type="button" className={cls} disabled={busy || full} title={full ? tr("{0} ta pin to'lgan", [MAX_PINS]) : tr("Shu pikselning spektrini Spektral tahlilga qo'shish")}
      onClick={() => run(() => spectrumFromIdentify(datasetId, values, lon, lat))}>
      <Pin size={11} /> {busy ? tr("Qo'shilmoqda…") : tr("Spektrga qo'shish")}
    </button>
  );
}

/** Tanlangan, hali yuklanmagan sahnadan shu nuqta spektrini olish (GET /scenes/{id}/spectrum). */
export function PinSceneButton({ lon, lat }: { lon: number; lat: number }) {
  const sceneId = useApp((s) => s.selectedSceneId);
  const scene = useApp((s) => s.scenes.find((x) => x.id === s.selectedSceneId));
  const { full, busy, run } = usePin();
  if (!sceneId) return null;
  return (
    <div className="flex items-center gap-2 rounded border border-dashed border-line px-2 py-1.5">
      <span className="flex-1 text-[11px] text-muted min-w-0 truncate" title={sceneId}>{tr("Tanlangan sahna:")}{" "}{scene ? `${scene.datetime.slice(0, 10)} · ${scene.platform ?? ""}` : sceneId}</span>
      <button type="button" className={cls} disabled={busy || full} title={tr("Sahnani yuklamasdan, asl pikseldan spektrni o'qib Spektral tahlilga qo'shish")}
        onClick={() => run(() => spectrumFromScene(sceneId, lon, lat))}>
        <Pin size={11} /> {busy ? tr("O'qilmoqda…") : tr("Sahna spektri")}
      </button>
    </div>
  );
}
