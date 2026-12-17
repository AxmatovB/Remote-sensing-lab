"use client";
import { tr } from "@/lib/i18n";
// AOI'ni o'rnatish va uning ma'lumotini (AoiInfo) hisoblash — xarita va AOI paneli uchun umumiy.
import { useApp } from "@/lib/store";
import type { Aoi, AoiGeometry } from "@/lib/types";
import { describeAoi, hasSelfIntersection, newId } from "@/lib/geo/aoi";
import { bboxOf } from "@/lib/geo/bounds";
import { useMapUi } from "./mapState";

const inflight = new Set<string>();

/** AOI ma'lumotini hisoblab, joriy AOI hali o'sha bo'lsa store'ga yozadi. */
export async function ensureAoiInfo(aoi: Aoi): Promise<void> {
  if (aoi.info || inflight.has(aoi.id)) return;
  inflight.add(aoi.id);
  useMapUi.getState().set({ aoiBusy: true });
  try {
    const res = await describeAoi(aoi.geometry);
    const cur = useApp.getState().aoi;
    if (cur && cur.id === aoi.id) {
      useApp.getState().setAoi({ ...cur, info: res.info });
      useMapUi.getState().set({
        aoiNote: res.source === "backend"
          ? tr("AOI ma'lumoti backend (/aoi/describe) tomonidan hisoblandi.")
          : res.warning ?? tr("AOI ma'lumoti brauzerda hisoblandi."),
      });
    }
  } catch {
    /* bekor qilingan */
  } finally {
    inflight.delete(aoi.id);
    useMapUi.getState().set({ aoiBusy: false });
  }
}

/** Yangi AOI o'rnatadi (eski AOI almashtiriladi) va ma'lumotini hisoblaydi. */
export function commitAoi(geometry: AoiGeometry, source: Aoi["source"], name: string, extra?: Partial<Aoi>, zoom = true): Aoi {
  const aoi: Aoi = { id: newId("aoi"), name, geometry, source, ...extra };
  useApp.getState().setAoi(aoi);
  useMapUi.getState().set({ aoiNote: null });
  if (hasSelfIntersection(geometry)) {
    useMapUi.getState().notify("warn", tr("Diqqat: AOI chegarasi o'zini kesib o'tadi — maydon noto'g'ri bo'lishi mumkin. Qayta chizing."));
  }
  void ensureAoiInfo(aoi);
  if (zoom) {
    const b = bboxOf(geometry);
    if (b) useApp.getState().zoomTo(b);
  }
  return aoi;
}

export function clearAoi() {
  useApp.getState().setAoi(null);
  useMapUi.getState().set({ aoiNote: null });
}
