"use client";
import { tr } from "@/lib/i18n";
// O'quv bo'limi: asoslar, sun'iy yo'ldoshlar va sensorlar (real ma'lumotnoma), spektral indekslar, laboratoriyalar.
import { ArrowLeft } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { LanguageSwitcher } from "@/components/layout/LanguageSwitcher";
import { useEffect, useState } from "react";
import { AppEffects } from "@/components/layout/AppEffects";
import { ErrorText, OfflineNotice, Spinner } from "@/components/ui/Feedback";
import { api, errorText } from "@/lib/api";
import { Basics } from "./Basics";
import { IndicesReference } from "./IndicesReference";
import { parseIndices, parseSatellites, type RefIndex, type RefSatellite } from "./refdata";
import { SatelliteTables } from "./SatelliteTables";
import { SpectrumWidget } from "./SpectrumWidget";

// Sahifaning pastki (og'ir) bo'limlari alohida chunk'larda yuklanadi
const Labs = dynamic(() => import("./Labs").then((m) => m.Labs), { loading: () => <Spinner /> });
const RealProjects = dynamic(() => import("./RealProjects"), { loading: () => <Spinner /> });

const SECTIONS = [
  ["asoslar", "Masofadan zondlash asoslari"],
  ["spektr", "Elektromagnit spektr"],
  ["sensorlar", "Sun'iy yo'ldoshlar va sensorlar"],
  ["indekslar", "Spektral indekslar"],
  ["labs", "Laboratoriyalar"],
  ["loyihalar", "Real loyihalar"],
] as const;

export function LearnPage() {
  const [sats, setSats] = useState<{ satellites: RefSatellite[]; sources: Record<string, string> } | null>(null);
  const [satErr, setSatErr] = useState<string | null>(null);
  const [indices, setIndices] = useState<RefIndex[] | null>(null);
  const [ixErr, setIxErr] = useState<string | null>(null);

  useEffect(() => {
    api.referenceSatellites().then((r) => setSats(parseSatellites(r))).catch((e) => setSatErr(errorText(e)));
    api.referenceIndices().then((r) => setIndices(parseIndices(r))).catch((e) => setIxErr(errorText(e)));
  }, []);

  // Ma'lumotnomalar asinxron yuklangani uchun sahifa balandligi o'zgaradi — URL dagi langarga (#lab-4, #ix-ndvi) qayta o'tamiz.
  const loaded = !!((sats || satErr) && (indices || ixErr));
  // Labs / Real loyihalar dinamik yuklangani uchun element hali bo'lmasligi mumkin — qisqa vaqt qayta urinamiz.
  useEffect(() => {
    if (!loaded || !window.location.hash) return;
    const id = decodeURIComponent(window.location.hash.slice(1));
    let tries = 0;
    let t: ReturnType<typeof setTimeout>;
    const tryScroll = () => {
      const el = document.getElementById(id);
      if (el) { el.scrollIntoView({ block: "start" }); return; }
      if (++tries < 20) t = setTimeout(tryScroll, 150);
    };
    tryScroll();
    return () => clearTimeout(t);
  }, [loaded]);

  return (
    <div className="min-h-screen bg-bg text-fg">
      <AppEffects />
      <header className="sticky top-0 z-10 h-10 flex items-center gap-3 px-3 border-b border-line bg-panel">
        <Link href="/" className="inline-flex items-center gap-1 text-xs hover:text-accent"><ArrowLeft size={14} /> {tr("Ish stantsiyasi")}</Link>
        <span className="text-sm font-semibold">{tr("O'rganish")}</span>
        <nav className="flex gap-1 overflow-x-auto flex-1" aria-label={tr("Bo'limlar")}>
          {SECTIONS.map(([id, t]) => <a key={id} href={`#${id}`} className="text-xs px-2 h-7 inline-flex items-center rounded hover:bg-hover whitespace-nowrap">{tr(t)}</a>)}
        </nav>
        <LanguageSwitcher />
      </header>
      <main className="max-w-6xl mx-auto px-4 py-6 space-y-10">
        <OfflineNotice />
        <section id="asoslar" className="space-y-3 scroll-mt-14">
          <h2 className="text-lg font-semibold">{tr("Masofadan zondlash asoslari")}</h2>
          <Basics />
        </section>
        <section id="spektr" className="space-y-3 scroll-mt-14">
          <h2 className="text-lg font-semibold">{tr("Elektromagnit spektr va kanallar")}</h2>
          <p className="text-xs text-muted max-w-3xl">{tr("To'lqin uzunligini o'zgartiring: chastota va foton energiyasi aniq formulalar bilan hisoblanadi, shu to'lqin uzunligini qamraydigan Sentinel-2 va Landsat kanallari ajratib ko'rsatiladi.")}</p>
          {sats ? <SpectrumWidget satellites={sats.satellites} /> : satErr ? <ErrorText>{tr("Kanal ma'lumotnomasini yuklab bo'lmadi:")}{" "}{satErr}</ErrorText> : <Spinner />}
        </section>
        <section id="sensorlar" className="space-y-3 scroll-mt-14">
          <h2 className="text-lg font-semibold">{tr("Sun'iy yo'ldoshlar va sensorlar")}</h2>
          {sats ? <SatelliteTables satellites={sats.satellites} sources={sats.sources} /> : satErr ? <ErrorText>{satErr}</ErrorText> : <Spinner />}
        </section>
        <section id="indekslar" className="space-y-3 scroll-mt-14">
          <h2 className="text-lg font-semibold">{tr("Spektral indekslar")}</h2>
          {indices ? <IndicesReference indices={indices} /> : ixErr ? <ErrorText>{ixErr}</ErrorText> : <Spinner />}
        </section>
        <section id="labs" className="space-y-3 scroll-mt-14">
          <h2 className="text-lg font-semibold">{tr("Laboratoriyalar")}</h2>
          <p className="text-xs text-muted max-w-3xl">{tr("Har bir laboratoriya ish stantsiyasidagi real vositalar bilan bajariladi: qadamdagi tugma ish stantsiyasini kerakli vosita yoki panel ochilgan holda ochadi, xaritada esa lab yo'riqnomasi ko'rinib turadi. Natijalar sizning AOI va tanlagan sahnangizdan hisoblanadi — bu yerda tayyor natija berilmaydi.")}</p>
          <Labs />
        </section>
        <section id="loyihalar" className="space-y-3 scroll-mt-14">
          <h2 className="text-lg font-semibold">{tr("Real loyihalar")}</h2>
          <p className="text-xs text-muted max-w-3xl">{tr("Uchta yo'naltirilgan loyiha shabloni: tugma ish stantsiyasini o'rganish hududi (taxminiy to'rtburchak — ma'muriy chegara emas), qidiruv filtrlari va ikki sanali pipeline shabloni bilan ochadi. Sahnalarni o'zingiz tanlaysiz va hisobni o'zingiz ishga tushirasiz — bu yerda oldindan hisoblangan natija yo'q.")}</p>
          <RealProjects />
        </section>
      </main>
    </div>
  );
}
