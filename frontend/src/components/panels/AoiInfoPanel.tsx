"use client";
import { tr } from "@/lib/i18n";
// O'ng panel: joriy AOI haqida ma'lumot (geodezik maydon va h.k. — POST /aoi/describe).
import { useEffect, useState } from "react";
import { Btn } from "@/components/ui/Button";
import { Empty, ErrorText, Spinner } from "@/components/ui/Feedback";
import { KV } from "@/components/ui/Section";
import { api, errorText } from "@/lib/api";
import { area, num } from "@/lib/format";
import { useApp } from "@/lib/store";

export function AoiInfoPanel() {
  const aoi = useApp((s) => s.aoi);
  const unit = useApp((s) => s.settings.areaUnit);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!aoi || aoi.info) return;
    let alive = true;
    setBusy(true); setErr(null);
    api.describeAoi(aoi.geometry)
      .then((info) => { if (alive && useApp.getState().aoi?.id === aoi.id) useApp.getState().setAoi({ ...aoi, info }); })
      .catch((e) => { if (alive) setErr(errorText(e)); })
      .finally(() => { if (alive) setBusy(false); });
    return () => { alive = false; };
  }, [aoi]);

  if (!aoi) return <Empty>{tr("AOI belgilanmagan.")}</Empty>;
  const i = aoi.info;
  return (
    <div className="space-y-2">
      <div className="text-sm font-semibold">{aoi.name}</div>
      {busy && <div className="flex items-center gap-2 text-xs text-muted"><Spinner />{" "}{tr("Hisoblanmoqda…")}</div>}
      <ErrorText>{err}</ErrorText>
      <KV rows={[
        ["Manba", aoi.source],
        ["Geometriya", aoi.geometry.type],
        [tr("Maydon (geodezik)"), i ? area(i.area_km2, unit) : "—"],
        ["Perimetr", i ? `${num(i.perimeter_km, 3)} km` : "—"],
        [tr("Markaz (centroid)"), i ? `${i.centroid[1].toFixed(5)}, ${i.centroid[0].toFixed(5)}` : "—"],
        [tr("Chegara (bbox)"), i ? i.bbox.map((x) => x.toFixed(4)).join(", ") : "—"],
        [tr("Tavsiya etilgan CRS"), i?.utm_crs ?? "—"],
      ]} />
      <div className="flex gap-1.5">
        {i && <Btn onClick={() => useApp.getState().zoomTo(i.bbox)}>{tr("AOI ga yaqinlashish")}</Btn>}
        <Btn onClick={() => useApp.getState().set({ leftPanel: "sources" })}>{tr("Sahna qidirish")}</Btn>
        <Btn variant="danger" onClick={() => { useApp.getState().setAoi(null); useApp.getState().set({ rightPanel: null }); }}>{tr("AOI ni tozalash")}</Btn>
      </div>
    </div>
  );
}
