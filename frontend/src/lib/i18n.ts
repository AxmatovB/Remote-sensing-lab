// UI tillari: o'zbek (lotin, yangi alifbo), rus, ingliz.
// Manba matnlar kodda o'zbekcha yoziladi va kalit sifatida ishlatiladi: tr("Qatlamlar") -> ru/en lug'atidan tarjima.
// O'zbekcha ko'rsatishda apostroflar yangi alifboga keltiriladi: o' -> oʻ, g' -> gʻ, tutuq belgisi -> ʼ.
import { create } from "zustand";
import type { JobStatus } from "./types";
import { EN } from "./locales/en";
import { RU } from "./locales/ru";

export type Locale = "uz" | "ru" | "en";
export const LOCALES: { id: Locale; label: string; short: string }[] = [
  { id: "uz", label: "Oʻzbekcha", short: "UZ" },
  { id: "ru", label: "Русский", short: "RU" },
  { id: "en", label: "English", short: "EN" },
];
const LS_KEY = "rslab.locale";
const DICTS: Record<Locale, Record<string, string> | null> = { uz: null, ru: RU, en: EN };

export const useLocale = create<{ locale: Locale; ready: boolean; setLocale: (l: Locale) => void; hydrate: () => void }>((set) => ({
  locale: "uz",
  ready: false,
  setLocale: (l) => {
    try { localStorage.setItem(LS_KEY, l); } catch { /* private rejim */ }
    if (typeof document !== "undefined") document.documentElement.lang = l;
    set({ locale: l });
  },
  hydrate: () => {
    let l: Locale = "uz";
    try {
      const v = localStorage.getItem(LS_KEY);
      if (v === "ru" || v === "en" || v === "uz") l = v;
      else {
        const nav = (navigator.language || "").slice(0, 2);
        l = nav === "ru" ? "ru" : nav === "en" ? "en" : "uz";
      }
    } catch { /* */ }
    if (typeof document !== "undefined") document.documentElement.lang = l;
    set({ locale: l, ready: true });
  },
}));

export const getLocale = (): Locale => useLocale.getState().locale;

/** Oʻzbek lotin yozuvining rasmiy belgilari: oʻ, gʻ (U+02BB) va tutuq belgisi ʼ (U+02BC). */
export function uzLatin(s: string): string {
  return s
    .replace(/([OoGg])['‘’`](?=[A-Za-z])/g, "$1\u02BB")
    .replace(/([A-Za-z\u02BB])['’](?=[A-Za-z])/g, "$1\u02BC");
}

function fill(s: string, args?: readonly unknown[]): string {
  if (!args || !args.length) return s;
  return s.replace(/\{(\d+)\}/g, (m, i) => (Number(i) < args.length ? String(args[Number(i)] ?? "") : m));
}

/** Tarjima: kalit — o'zbekcha manba matn. {0}, {1} — argumentlar. */
export function tr(key: string, args?: readonly unknown[]): string {
  const loc = getLocale();
  const d = DICTS[loc];
  const s = d ? (d[key] ?? d[key.trim()] ?? key) : uzLatin(key);
  return fill(s, args);
}

/** Serverdan kelgan (yoki boshqa dinamik) o'zbekcha matn: o'zbek rejimida yangi alifboga keltiriladi,
 *  boshqa tillarda lug'atda bo'lsa tarjima qilinadi, aks holda o'zicha qoladi. */
export function tx(s: string | null | undefined): string {
  if (!s) return "";
  const loc = getLocale();
  const d = DICTS[loc];
  return d ? (d[s] ?? s) : uzLatin(s);
}

/** Qiymatlari o'zbekcha matn bo'lgan lug'at: o'qilganda joriy tilga tarjima qilinadi. */
export function trMap<T extends Record<string, string>>(m: T): T {
  return new Proxy(m, {
    get(target, k) {
      const v = (target as Record<string | symbol, unknown>)[k];
      return typeof v === "string" ? tr(v) : v;
    },
  });
}

/** Maydon birligi: gektar (uz "ga", ru "га", en "ha"). */
export const haUnit = () => ({ uz: "ga", ru: "га", en: "ha" })[getLocale()];


export const CATEGORY_ORDER = [
  "Data", "Raster Analysis", "Image Enhancement", "Spectral Indices", "Classification",
  "Change Detection", "SAR (Radar)", "Vector Analysis", "Geometry", "Conversion", "Statistics",
];

export const CATEGORY_LABEL: Record<string, string> = trMap({
  "Data": "Ma'lumot olish (Data)",
  "Raster Analysis": "Raster tahlil (Raster Analysis)",
  "Image Enhancement": "Tasvirni yaxshilash (Image Enhancement)",
  "Spectral Indices": "Spektral indekslar (Spectral Indices)",
  "Classification": "Klassifikatsiya (Classification)",
  "Change Detection": "O'zgarishlarni aniqlash (Change Detection)",
  "SAR (Radar)": "Radar (SAR, Sentinel-1)",
  "Vector Analysis": "Vektor tahlil (Vector Analysis)",
  "Geometry": "Geometriya (Geometry)",
  "Conversion": "Konvertatsiya (Conversion)",
  "Statistics": "Statistika (Statistics)",
});

export const STATUS_LABEL: Record<JobStatus, string> = trMap({
  waiting: "Kutmoqda (oldingi qadam)",
  queued: "Navbatda",
  running: "Bajarilmoqda",
  done: "Tayyor",
  failed: "Xato",
  cancelled: "Bekor qilindi",
});

export function statusLabel(s: string): string {
  if (s === "waiting") return tr("Kutmoqda");
  return STATUS_LABEL[s as JobStatus] ?? s;
}

export const PARAM_TYPE_LABEL: Record<string, string> = trMap({
  raster: "Raster", vector: "Vektor", scene: "Sahna (Scene)", aoi: "AOI", number: "Son", integer: "Butun son",
  string: "Matn", enum: "Tanlov", bool: "Ha/Yo'q", bands: "Kanallar (Bands)", band: "Kanal (Band)",
  expression: "Ifoda (Expression)", json: "JSON",
});

export const EDU_LABEL: Record<string, string> = trMap({
  what: "Bu nima?",
  why: "Nima uchun kerak?",
  inputs: "Kirish ma'lumotlari",
  formula: "Formula",
  interpretation: "Natijani talqin qilish",
  limitations: "Cheklovlar",
  references: "Manbalar",
});

export const COLORMAPS = ["gray", "ndvi", "water", "diverging", "change", "viridis"] as const;

/** Rang shkalalari — backend/app/engine/render.py dagi CMAPS bilan bir xil (legend va preview uchun). */
export const CMAP_STOPS: Record<string, [number, [number, number, number]][]> = {
  ndvi: [[0, [165, 0, 38]], [0.25, [244, 109, 67]], [0.45, [254, 224, 139]], [0.6, [217, 239, 139]], [0.75, [102, 189, 99]], [1, [0, 104, 55]]],
  water: [[0, [140, 81, 10]], [0.45, [246, 232, 195]], [0.55, [199, 234, 229]], [0.75, [53, 151, 143]], [1, [1, 70, 140]]],
  diverging: [[0, [49, 54, 149]], [0.25, [116, 173, 209]], [0.5, [255, 255, 191]], [0.75, [244, 109, 67]], [1, [165, 0, 38]]],
  change: [[0, [202, 0, 32]], [0.5, [247, 247, 247]], [1, [5, 113, 176]]],
  gray: [[0, [0, 0, 0]], [1, [255, 255, 255]]],
  viridis: [[0, [68, 1, 84]], [0.25, [59, 82, 139]], [0.5, [33, 145, 140]], [0.75, [94, 201, 98]], [1, [253, 231, 37]]],
};

export function cmapGradient(name: string): string {
  const st = CMAP_STOPS[name] ?? CMAP_STOPS.gray;
  return `linear-gradient(to right, ${st.map(([p, c]) => `rgb(${c.join(",")}) ${p * 100}%`).join(", ")})`;
}

/** Statistika kalitlari (hisobot va qatlam statistikasi jadvallari uchun). Qisqartmalar saqlanadi. */
export const STAT_LABEL: Record<string, string> = trMap({
  count: "Piksellar (N)", min: "min", max: "max", mean: "o'rtacha", std: "σ (std)",
  p2: "P2", median: "mediana", p98: "P98", sum: "yig'indi",
});

/** Hisobot (job report) kalitlari uchun o'zbekcha nomlar. Ro'yxatda bo'lmagan kalit "_" → bo'sh joy bilan ko'rsatiladi. */
export const REPORT_LABEL: Record<string, string> = trMap({
  summary: "Xulosa", stats: "Statistika", statistics: "Statistika", histogram: "Gistogramma",
  trace: "Piksel bo'yicha hisoblash (pixel trace)", pixel: "Piksel", formula: "Formula", reference: "Manba",
  index: "Indeks", index_stats: "Indeks statistikasi", class_shares: "Talqin oraliqlari bo'yicha ulush",
  classes: "Sinflar", class_areas: "Sinflar maydoni", class_areas_before: "Sinflar maydoni (oldin)",
  class_areas_after: "Sinflar maydoni (keyin)", raster_class_areas: "Raster sinflari maydoni", class_legend: "Sinflar legendasi",
  accuracy: "Aniqlik (accuracy)", per_class: "Sinflar bo'yicha", feature_importance: "Kanallar ahamiyati (feature importance)",
  training: "O'quv namunalari", samples: "Namunalar", clusters: "Klasterlar", iterations: "Iteratsiyalar", inertia: "Inertsiya (WCSS)",
  thresholds: "Chegaralar", transition_matrix: "O'tish matritsasi", change_areas: "O'zgarish maydonlari",
  difference_stats: "Farq statistikasi", cloud_stats: "Bulut statistikasi", cloudmask: "Bulut maskasi", spectrum: "Spektr",
  acquisition: "Ma'lumot olish", bands: "Kanallar", band: "Kanal", mapping: "Moslik", measurements: "O'lchovlar",
  polygons_by_class: "Sinflar bo'yicha poligonlar", worldcover_composition: "WorldCover tarkibi", zonal: "Zonal statistika",
  groups: "Guruhlar", mode: "Rejim", composite: "Kompozit", calculator: "Kalkulyator", clip: "Kesish", merge: "Birlashtirish",
  mosaic: "Mozaika", resample: "Qayta namunalash", reproject: "Qayta proyeksiyalash", extract: "Ajratish", dos: "DOS",
  valid_area_km2: "Yaroqli maydon (km²)", pixel_area_m2: "Piksel maydoni (m²)", total_pixels: "Jami piksellar",
  outside_range: "Diapazondan tashqari", outside_histogram: "Gistogrammadan tashqari piksellar", histogram_range: "Gistogramma oralig'i",
  percentiles: "Persentillar", pixels: "Piksellar", percent: "Ulush (%)", area_km2: "Maydon (km²)", area_ha: "Maydon (ga)",
  area_m2: "Maydon (m²)", label: "Nomi", name: "Nomi", from: "dan", to: "gacha", value: "Qiymat", code: "Kod", color: "Rang",
  overall_accuracy: "Umumiy aniqlik (OA)", overall_accuracy_ci95: "OA 95% ishonch oralig'i", kappa: "Kappa (κ)",
  producers_accuracy: "Producer's accuracy (PA)", users_accuracy: "User's accuracy (UA)",
  evi_out_of_range_note: "EVI: [-1, 1] dan tashqari qiymatlar",
  ndvi: "NDVI", ndwi: "NDWI", mndwi: "MNDWI", ndbi: "NDBI", savi: "SAVI", evi: "EVI", nbr: "NBR",
});

export const reportLabel = (k: string): string =>
  (k in REPORT_LABEL ? REPORT_LABEL[k] : k in STAT_LABEL ? STAT_LABEL[k] : undefined) ?? k.replace(/_/g, " ");

/** /scenes/{id} metadata kalitlari (backend inglizcha kalit qaytaradi) uchun o'zbekcha nomlar. */
export const SCENE_META_LABEL: Record<string, string> = trMap({
  "Acquisition Date": "Olingan sana",
  "Satellite ID": "Sun'iy yo'ldosh",
  "Sensor": "Sensor",
  "Scene ID": "Sahna ID",
  "Data Type": "Ma'lumot turi",
  "Cloud Cover (%)": "Bulutlilik (%)",
  "CRS": "Proyeksiya (CRS)",
  "Pixel Size (m)": "Piksel o'lchami (m)",
  "Bands": "Kanallar (bands)",
  "Processing Level": "Ishlov darajasi (processing level)",
  "Processing Baseline": "Processing baseline",
  "MGRS Tile / WRS Path-Row": "MGRS tayl / WRS path-row",
  "Sun Elevation (°)": "Quyosh balandligi (°)",
  "Sun Azimuth (°)": "Quyosh azimuti (°)",
  "Provider": "Provayder",
  "STAC": "STAC",
  "License": "Litsenziya",
  "Real Data": "Haqiqiy ma'lumot",
  "Instrument Mode": "Rejim (instrument mode)",
  "Polarizations": "Polarizatsiya",
  "Product Type": "Mahsulot turi",
  "Orbit State": "Orbita yo'nalishi",
  "Relative Orbit": "Nisbiy orbita",
  "Superseded Versions": "Eski versiyalar (superseded)",
  "BOA Offset Applied in COG": "BOA offset COG'da qo'llangan",
  "Reflectance Scale/Offset": "Reflectance: scale / offset",
});
