"use client";
import { tr, LOCALES, useLocale } from "@/lib/i18n";
import { useMemo, useState } from "react";
import { Dialog } from "@/components/ui/Dialog";
import { Btn } from "@/components/ui/Button";
import { apiBase, downloadUrl } from "@/lib/api";
import { useApp } from "@/lib/store";
import { buildState } from "@/components/panels/projectActions";
import { downloadJson, safeName } from "@/components/ui/download";
import { downloadJobReport } from "@/components/jobs/JobView";
import { toolName } from "@/components/jobs/actions";
import { dateTime } from "@/lib/format";

function SettingsDialog() {
  const theme = useApp((s) => s.theme);
  const settings = useApp((s) => s.settings);
  const online = useApp((s) => s.backendOnline);
  const set = useApp((s) => s.set);
  const setSettings = useApp((s) => s.setSettings);
  const locale = useLocale((x) => x.locale);
  const setLocale = useLocale((x) => x.setLocale);
  return (
    <Dialog title={tr("Sozlamalar")} onClose={() => set({ dialog: null })}>
      <div className="space-y-3 text-xs">
        <div>
          <span className="lbl">{tr("Interfeys tili")}</span>
          <div className="flex gap-1">
            {LOCALES.map((l) => <Btn key={l.id} variant={locale === l.id ? "primary" : "default"} onClick={() => setLocale(l.id)}>{l.label}</Btn>)}
          </div>
        </div>
        <div>
          <span className="lbl">{tr("Mavzu (Theme)")}</span>
          <div className="flex gap-1">
            <Btn variant={theme === "light" ? "primary" : "default"} onClick={() => set({ theme: "light" })}>{tr("Yorug'")}</Btn>
            <Btn variant={theme === "dark" ? "primary" : "default"} onClick={() => set({ theme: "dark" })}>{tr("Qorong'i")}</Btn>
          </div>
        </div>
        <div>
          <span className="lbl">{tr("Maydon birligi")}</span>
          <select className="inp" value={settings.areaUnit} onChange={(e) => setSettings({ areaUnit: e.target.value as "km2" | "ha" })}>
            <option value="km2">km²</option>
            <option value="ha">{tr("gektar (ga)")}</option>
          </select>
        </div>
        <div>
          <span className="lbl">{tr("Koordinata formati")}</span>
          <select className="inp" value={settings.coordFormat} onChange={(e) => setSettings({ coordFormat: e.target.value as "dd" | "dms" })}>
            <option value="dd">{tr("O'nlik daraja (41.31100, 69.27970)")}</option>
            <option value="dms">{tr("Daraja-minut-sekund (41°18′39.6″N)")}</option>
          </select>
        </div>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={settings.autosave} onChange={(e) => setSettings({ autosave: e.target.checked })} />
          {tr("Avtomatik saqlash (saqlangan loyiha o'zgarganda)")}
        </label>
        <div>
          <span className="lbl">{tr("Backend API manzili")}</span>
          <div className="font-mono text-[11px] bg-panel-2 border border-line rounded px-2 py-1 break-all">{apiBase()}</div>
          <div className="text-[11px] text-muted mt-1">
            {tr("Holat:")}{" "}{online === null ? tr("tekshirilmoqda…") : online ? tr("ulangan") : tr("aloqa yo'q")}{tr(". Manzil")}{" "}<code>NEXT_PUBLIC_API_URL</code> {tr("muhit o'zgaruvchisi bilan beriladi.")}
          </div>
        </div>
      </div>
    </Dialog>
  );
}

function ExportDialog() {
  const layers = useApp((s) => s.layers);
  const selected = useApp((s) => s.selectedLayerId);
  const set = useApp((s) => s.set);
  const dsLayers = useMemo(() => [...layers].reverse().filter((l) => l.datasetId), [layers]);
  const [layerId, setLayerId] = useState<string>(dsLayers.find((l) => l.id === selected)?.id ?? dsLayers[0]?.id ?? "");
  const layer = dsLayers.find((l) => l.id === layerId);
  const localVectors = layers.filter((l) => !l.datasetId && l.geojson);

  const saveJson = (data: unknown, name: string) => downloadJson(name, data);
  const jobs = useApp((s) => s.jobs);
  const doneJobs = useMemo(() => jobs.filter((j) => j.status === "done" && j.result?.report && Object.keys(j.result.report).length > 0)
    .sort((a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? "")), [jobs]);
  const [jobId, setJobId] = useState("");
  const job = doneJobs.find((j) => j.id === jobId) ?? doneJobs[0];

  return (
    <Dialog title={tr("Eksport")} onClose={() => set({ dialog: null })} width={480}>
      <div className="space-y-4 text-xs">
        <section className="space-y-2">
          <div className="font-semibold">{tr("Qatlam (server dataset)")}</div>
          {dsLayers.length === 0 ? (
            <div className="text-muted">{tr("Xaritada server datasetidan qatlam yo'q. Avval sahna yuklang yoki algoritm ishga tushiring.")}</div>
          ) : (
            <>
              <select className="inp" aria-label={tr("Qatlam")} value={layerId} onChange={(e) => setLayerId(e.target.value)}>
                {dsLayers.map((l) => <option key={l.id} value={l.id}>{l.name} ({l.kind})</option>)}
              </select>
              {layer && (
                <div className="flex flex-wrap gap-1.5">
                  {layer.kind === "raster" ? (
                    <>
                      <a className="inline-flex items-center h-7 px-2.5 rounded border border-line bg-panel-2 hover:bg-hover" href={downloadUrl(layer.datasetId!, "tif")} target="_blank" rel="noreferrer">{tr("GeoTIFF (asl CRS, float32)")}</a>
                      <a className="inline-flex items-center h-7 px-2.5 rounded border border-line bg-panel-2 hover:bg-hover" href={downloadUrl(layer.datasetId!, "png")} target="_blank" rel="noreferrer">{tr("PNG (joriy uslub)")}</a>
                    </>
                  ) : (
                    <a className="inline-flex items-center h-7 px-2.5 rounded border border-line bg-panel-2 hover:bg-hover" href={downloadUrl(layer.datasetId!, "geojson")} target="_blank" rel="noreferrer">{tr("GeoJSON (EPSG:4326)")}</a>
                  )}
                </div>
              )}
            </>
          )}
        </section>
        {localVectors.length > 0 && (
          <section className="space-y-2">
            <div className="font-semibold">{tr("Lokal vektor qatlamlar")}</div>
            <div className="flex flex-wrap gap-1.5">
              {localVectors.map((l) => (
                <Btn key={l.id} onClick={() => saveJson(l.geojson, `${safeName(l.name)}.geojson`)}>{l.name}{tr(".geojson")}</Btn>
              ))}
            </div>
          </section>
        )}
        <section className="space-y-2">
          <div className="font-semibold">{tr("Vazifa hisoboti (JSON)")}</div>
          {doneJobs.length === 0 ? (
            <div className="text-muted">{tr("Bu sessiyada hisobotli tugagan vazifa yo'q. Tarixdagi vazifa uchun: pastki paneldagi \"Hisobot\" tugmasi → o'ng panelda \"Hisobot (JSON)\".")}</div>
          ) : (
            <div className="flex gap-1.5">
              <select className="inp" aria-label={tr("Vazifa")} value={job?.id ?? ""} onChange={(e) => setJobId(e.target.value)}>
                {doneJobs.map((j) => <option key={j.id} value={j.id}>{toolName(j.tool_id)} · {dateTime(j.created_at)} · {j.id.slice(0, 8)}</option>)}
              </select>
              <Btn disabled={!job} onClick={() => job && downloadJobReport(job)}>{tr("Hisobot (JSON)")}</Btn>
            </div>
          )}
          <div className="text-[11px] text-muted">{tr("Hisobot jadvallarini (sinflar maydoni, confusion matrix, zonal statistika) CSV sifatida vazifa hisobotidagi \"CSV\" tugmalari bilan yuklab olish mumkin.")}</div>
        </section>
        <section className="space-y-2">
          <div className="font-semibold">{tr("Loyiha")}</div>
          <div className="text-muted">{tr("Qatlamlar, AOI va xarita ko'rinishi JSON fayl sifatida (serverga saqlash uchun \"Saqlash\" tugmasidan foydalaning).")}</div>
          <Btn onClick={() => {
            const s = useApp.getState();
            saveJson({ name: s.projectName, state: buildState() }, `${s.projectName.replace(/[^\w.-]+/g, "_") || "loyiha"}.rslab.json`);
          }}>{tr("Loyiha holatini yuklab olish (.json)")}</Btn>
          {useApp.getState().aoi && (
            <Btn onClick={() => {
              const a = useApp.getState().aoi!;
              saveJson({ type: "Feature", properties: { name: a.name, source: a.source }, geometry: a.geometry }, `${a.name.replace(/[^\w.-]+/g, "_") || "aoi"}.geojson`);
            }}>{tr("AOI (GeoJSON)")}</Btn>
          )}
        </section>
      </div>
    </Dialog>
  );
}

export function Dialogs() {
  const dialog = useApp((s) => s.dialog);
  if (dialog === "settings") return <SettingsDialog />;
  if (dialog === "export") return <ExportDialog />;
  return null;
}
