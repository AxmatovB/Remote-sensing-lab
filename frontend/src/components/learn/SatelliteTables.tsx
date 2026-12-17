"use client";
import { tr } from "@/lib/i18n";
// /reference/satellites ma'lumotnomasi: kanallar (to'lqin uzunligi, ruxsat), orbita, qayta kuzatish, manbalar.
import { bandRangeUm, type RefSatellite } from "./refdata";

function BandTable({ s }: { s: RefSatellite }) {
  const bands = s.bands ?? [];
  if (!bands.length) return null;
  const hasRange = bands.some((b) => bandRangeUm(b));
  return (
    <div className="overflow-auto thin-scroll">
      <table className="tbl">
        <thead>
          <tr>
            <th>{tr("Kanal")}</th><th>{tr("Nomi")}</th><th title={tr("STAC eo:common_name — platformadagi kanal nomi")}>{tr("Umumiy nom")}</th>
            {hasRange && <th className="num">{tr("Diapazon, µm")}</th>}
            {bands.some((b) => b.center_nm) && <th className="num">{tr("Markaz, nm")}</th>}
            <th className="num">{tr("Ruxsat, m")}</th><th>{tr("Izoh")}</th>
          </tr>
        </thead>
        <tbody>
          {bands.map((b) => {
            const r = bandRangeUm(b);
            return (
              <tr key={b.id}>
                <td className="font-mono">{b.id}</td>
                <td>{b.name ?? ""}{b.uz ? <span className="text-muted"> — {b.uz}</span> : null}</td>
                <td className="font-mono">{b.common ?? "—"}</td>
                {hasRange && <td className="num">{r ? `${r[0].toFixed(3)}–${r[1].toFixed(3)}` : "—"}</td>}
                {bands.some((x) => x.center_nm) && <td className="num">{b.center_nm ?? "—"}{b.bandwidth_nm ? ` (±${b.bandwidth_nm / 2})` : ""}</td>}
                <td className="num">{b.res_m ?? "—"}</td>
                <td className="text-muted">{b.note ?? (b.asset === null ? tr("Bu mahsulotda yo'q") : "")}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function SatelliteTables({ satellites, sources }: { satellites: RefSatellite[]; sources: Record<string, string> }) {
  return (
    <div className="space-y-6">
      {satellites.map((s) => (
        <article key={s.key} className="space-y-2">
          <h3 className="text-sm font-semibold">{s.name} <span className="text-muted font-normal">· {s.agency}</span></h3>
          <table className="tbl max-w-3xl">
            <tbody>
              {s.sensor && <tr><th className="w-48">Sensor</th><td>{s.sensor}</td></tr>}
              {s.launch && <tr><th>{tr("Uchirilgan")}</th><td>{Object.entries(s.launch).map(([k, v]) => `${k}: ${v}`).join("; ")}</td></tr>}
              {s.orbit && <tr><th>{tr("Orbita")}</th><td>{[s.orbit.type, s.orbit.altitude_km && `${s.orbit.altitude_km} km`, s.orbit.inclination_deg && tr("og'ish {0}°", [s.orbit.inclination_deg]), s.orbit.local_time && tr("mahalliy vaqt {0}", [s.orbit.local_time])].filter(Boolean).join(", ")}</td></tr>}
              {s.swath_km && <tr><th>{tr("Qamrov kengligi (swath)")}</th><td>{s.swath_km} km</td></tr>}
              {s.temporal && <tr><th>{tr("Qayta kuzatish (revisit)")}</th><td>{s.temporal}</td></tr>}
              {s.spatial && <tr><th>{tr("Fazoviy ruxsat")}</th><td>{s.spatial}</td></tr>}
              {s.radiometric_bits ? <tr><th>{tr("Radiometrik ruxsat")}</th><td>{s.radiometric_bits} bit</td></tr> : null}
              {s.uses?.length ? <tr><th>{tr("Qo'llanilishi")}</th><td>{s.uses.join("; ")}</td></tr> : null}
              {s.source && <tr><th>{tr("Manba")}</th><td><a className="text-accent hover:underline break-all" href={s.source} target="_blank" rel="noreferrer">{s.source}</a></td></tr>}
            </tbody>
          </table>
          <BandTable s={s} />
        </article>
      ))}
      {Object.keys(sources).length > 0 && (
        <div>
          <h3 className="text-sm font-semibold mb-1">{tr("Rasmiy manbalar")}</h3>
          <ul className="text-xs list-disc pl-5 space-y-0.5">
            {Object.entries(sources).map(([k, v]) => <li key={k}><span className="text-muted">{k}:</span> <a className="text-accent hover:underline break-all" href={v} target="_blank" rel="noreferrer">{v}</a></li>)}
          </ul>
        </div>
      )}
    </div>
  );
}
