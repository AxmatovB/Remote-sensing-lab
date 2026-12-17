// Real loyihalar (Real Projects) — yo'naltirilgan shablonlar. Bu yerda TAYYOR NATIJA YO'Q:
// har bir loyiha faqat o'rganish hududini (taxminiy to'rtburchak), qidiruv filtrlarini va pipeline shablonini beradi;
// hisob-kitobni foydalanuvchi o'zi tanlagan real sahnalarda ishga tushiradi.
//
// Hudud to'rtburchaklari ushbu ilova muallifi tomonidan tanlangan TAXMINIY o'rganish oynalari (WGS84, EPSG:4326).
// Ular ma'muriy chegara EMAS. Maydon brauzerda geodezik usulda (lib/geo/geodesy.ts) hisoblanadi.
// Chegaralar backend limitlariga mos: AOI ≤ 2500 km² (RSLAB_MAX_AOI_KM2), piksellar ≤ 25 mln (max_pixels).
//
// Indekslar va chegaralar manbalari:
//  - NDBI: Zha, Gao, Ni (2003), Int. J. Remote Sensing 24(3):583–594.
//  - MNDWI: Xu (2006), Int. J. Remote Sensing 27(14):3025–3033 (suv uchun boshlang'ich chegara 0).
//  - NDVI: Rouse va b. (1974); talqin oraliqlari backend engine/indices.py dagi INDICES bilan bir xil.

import type { PeriodKey } from "@/lib/projects";

export type ProjectIndex = "ndbi" | "mndwi" | "ndvi";

export interface ProjectPeriod { key: PeriodKey; label: string; start: string; end: string; note: string }

export interface RealProject {
  id: string;
  title: string;
  short: string;
  goal: string;
  bbox: [number, number, number, number];   // [minLon, minLat, maxLon, maxLat]
  aoiName: string;
  aoiNote: string;
  collection: string;
  maxCloud: number;
  resolution: 10 | 20;
  periods: [ProjectPeriod, ProjectPeriod];
  index: ProjectIndex;
  threshold: { breaks: string; labels: string; note: string };
  availability: string;
  theory: { id: string; label: string }[];
  cautions: string[];
  questions: { q: string; a: string }[];
}

export const PROJECTS: RealProject[] = [
  {
    id: "tashkent-urban",
    title: "Toshkent shahrining oʻsishi: 2020 va 2025",
    short: "NDBI boʻyicha qurilgan hudud ulushi va uning oʻzgarishi",
    goal: "Bir xil mavsumdagi (avgust–sentyabr) ikki Sentinel-2 L2A sahnasida NDBI hisoblab, qurilgan/ochiq yer ehtimoli yuqori piksellar maydonini solishtirish va oʻzgarish xaritasini olish.",
    bbox: [69.10, 41.20, 69.45, 41.43],
    aoiName: "Toshkent — taxminiy oʻrganish toʻrtburchagi",
    aoiNote: "69.10–69.45° E, 41.20–41.43° N. Shahar va uning atrofini qamraydigan taxminiy toʻrtburchak; Toshkent shahrining maʼmuriy chegarasi emas.",
    collection: "sentinel-2-l2a",
    maxCloud: 10,
    resolution: 10,
    periods: [
      { key: "A", label: "2020 yil, avgust–sentyabr", start: "2020-08-01", end: "2020-09-30", note: "Yozning oxiri: oʻsimlik toʻliq rivojlangan, qor yoʻq, quyosh balandligi yuqori." },
      { key: "B", label: "2025 yil, avgust–sentyabr", start: "2025-08-01", end: "2025-09-30", note: "Xuddi shu mavsum — fenologiya farqi oʻzgarish deb qabul qilinmasligi uchun." },
    ],
    index: "ndbi",
    threshold: { breaks: "0", labels: "NDBI < 0 (boshqa); NDBI ≥ 0 (qurilgan yoki ochiq yer)", note: "NDBI ≥ 0 — boshlangʻich chegara. Ochiq tuproq ham musbat NDBI beradi, shuning uchun natijani tabiiy rang kompoziti bilan tekshiring va chegarani gistogramma boʻyicha moslang." },
    availability: "Sentinel-2 L2A 2017 yildan boshlab global mavjud; 2020 va 2025 yillar uchun sahnalar mavjudligini qidiruv natijasi koʻrsatadi.",
    theory: [
      { id: "ix-ndbi", label: "NDBI" },
      { id: "asos-imzo", label: "Spektral imzo" },
      { id: "lab-9", label: "Lab: oʻzgarishlarni aniqlash" },
    ],
    cautions: [
      "Ikki sahna bir xil MGRS tayldan va iloji boricha bir xil oydan boʻlsin; AOI qoplanishi 100% ga yaqin sahnani tanlang.",
      "NDBI ochiq tuproq va quruq oʻtloqni ham \"qurilgan\" deb koʻrsatishi mumkin — bu indeksning maʼlum cheklovi.",
      "10 m da bu hudud ~7.5 mln piksel: yuklash bir necha daqiqa olishi mumkin.",
    ],
    questions: [
      { q: "Nega ikki sana bir xil mavsumdan tanlanadi?", a: "Oʻsimlik qoplami mavsum boʻyicha oʻzgaradi (bahorda yashil, kuzda quruq). Turli mavsumdagi sahnalar solishtirilsa, fenologik farq qurilish oʻzgarishi deb notoʻgʻri talqin qilinadi." },
      { q: "NDBI nega ochiq tuproqni ham qurilgan hududdan ajrata olmaydi?", a: "NDBI = (SWIR − NIR) / (SWIR + NIR). Quruq tuproq ham beton kabi SWIR da NIR dan yuqori qaytaradi, shuning uchun ikkalasida ham NDBI musbat. Ajratish uchun qoʻshimcha maʼlumot (NDVI, tekstura, nazoratli klassifikatsiya) kerak." },
    ],
  },
  {
    id: "aral-sea",
    title: "Orol dengizining qisqarishi (MNDWI)",
    short: "Suv yuzasi maydonini ikki sanada solishtirish",
    goal: "Bir xil mavsumdagi (avgust–sentyabr) ikki sanada MNDWI boʻyicha suv / quruqlik xaritasini yasash, suv maydonini (km²) hisoblash va oʻzgarishni xaritada koʻrsatish.",
    bbox: [59.35, 44.95, 59.95, 45.35],
    aoiName: "Orol dengizi — sharqiy havza, taxminiy oʻrganish toʻrtburchagi",
    aoiNote: "59.35–59.95° E, 44.95–45.35° N (sobiq Vozrojdeniya orolidan sharqda, Janubiy Orolning sharqiy havzasi). Taxminiy toʻrtburchak; maʼmuriy yoki qirgʻoq chegarasi emas. UTM 40-zona ichida qoladi.",
    collection: "sentinel-2-l2a",
    maxCloud: 10,
    resolution: 20,
    periods: [
      { key: "A", label: "Erta davr, avgust–sentyabr (masalan 2017)", start: "2017-08-01", end: "2017-09-30", note: "Sentinel-2A 2015-yil iyunda uchirilgan; AWSʼdagi L2A COG arxivi asosan 2017 dan boshlanadi. 2016 ni ham sinab koʻrishingiz mumkin — mavjudligini qidiruv natijasi koʻrsatadi." },
      { key: "B", label: "Soʻnggi davr, avgust–sentyabr (masalan 2025)", start: "2025-08-01", end: "2025-09-30", note: "Xuddi shu oylar: mavsumiy suv sathi farqi kamroq taʼsir qiladi." },
    ],
    index: "mndwi",
    threshold: { breaks: "0", labels: "Quruqlik (MNDWI < 0); Suv (MNDWI ≥ 0)", note: "MNDWI ≥ 0 — Xu (2006) taklif qilgan boshlangʻich chegara. Sayoz, shoʻr yoki loyqa suvda chegarani gistogramma boʻyicha tekshiring." },
    availability: "Sentinel-2 maʼlumoti 2015–2016 dan bor, lekin AWSʼdagi L2A COGʻlar asosan ~2017 dan global; mavjudligini qidiruv natijasi koʻrsatadi. Uzoqroq tarix (2013+) uchun Landsat 8/9 toʻplamidan ham foydalanish mumkin.",
    theory: [
      { id: "ix-mndwi", label: "MNDWI" },
      { id: "ix-ndwi", label: "NDWI" },
      { id: "lab-9", label: "Lab: oʻzgarishlarni aniqlash" },
    ],
    cautions: [
      "Hudud ~2100 km²: 20 m ruxsatda yuklang (MNDWI green 10 m va SWIR1 20 m kanallardan hisoblanadi).",
      "Bu hudud bir necha MGRS tayllar chegarasiga tushishi mumkin — sahnaning \"AOI qoplanishi\" foizini tekshiring; toʻliq qoplamasa, bir sanadagi qoʻshni sahnalarni raster.mosaic bilan birlashtiring.",
      "Shoʻr qobiq (shoʻrxok) va nam qum ham yorqin koʻrinadi — natijani tabiiy rang kompoziti bilan solishtiring.",
    ],
    questions: [
      { q: "Nega bu loyihada NDWI emas, MNDWI tanlangan?", a: "MNDWI = (Green − SWIR1) / (Green + SWIR1). Quruqlik yuzalari (tuproq, qurilma) SWIR1 da NIR dan koʻra kuchliroq qaytaradi, shuning uchun MNDWI ularni suvdan yaxshiroq ajratadi; suv esa SWIR ni deyarli toʻliq yutadi." },
      { q: "Suv maydoni farqini qanday hisoblaysiz?", a: "Har bir sana uchun stats.class_area hisobotidagi \"Suv\" sinfi maydonini (km²) oling va ayiring. change.landcover oʻtish matritsasi esa qaysi piksellar suvdan quruqlikka (va aksincha) oʻtganini koʻrsatadi." },
    ],
  },
  {
    id: "agri-mirzachul",
    title: "Qishloq xoʻjaligi monitoringi: bir mavsum ichida NDVI",
    short: "Bahor va yoz oxiridagi NDVI — ekinlar fenologiyasi",
    goal: "Bir yilning ikki sanasida (bahor oxiri va yoz oxiri) NDVI ni hisoblab, dalalardagi oʻsimlik holati qanday oʻzgarganini xarita va maydonlar bilan solishtirish.",
    bbox: [68.50, 40.40, 68.75, 40.60],
    aoiName: "Mirzachoʻl (Sirdaryo viloyati) — taxminiy oʻrganish toʻrtburchagi",
    aoiNote: "68.50–68.75° E, 40.40–40.60° N, Guliston shahridan gʻarbdagi sugʻoriladigan yerlar. Taxminiy toʻrtburchak; maʼmuriy chegara emas. Dalalar borligini tabiiy rang kompoziti bilan oʻzingiz tekshiring.",
    collection: "sentinel-2-l2a",
    maxCloud: 10,
    resolution: 10,
    periods: [
      { key: "A", label: "Bahor oxiri (masalan 2025, aprel oxiri – may)", start: "2025-04-25", end: "2025-05-25", note: "Odatda kuzgi bugʻdoy yashil, gʻoʻza esa endi unib chiqqan boʻladi." },
      { key: "B", label: "Yoz oxiri (masalan 2025, iyul oxiri – avgust)", start: "2025-07-25", end: "2025-08-25", note: "Odatda bugʻdoy oʻrib olingan, gʻoʻza va boshqa yozgi ekinlar eng yashil davrda." },
    ],
    index: "ndvi",
    threshold: { breaks: "", labels: "", note: "Chegaralar boʻsh qoldirilgan: classify.threshold NDVI uchun standart talqin oraliqlarini qoʻllaydi (backend indices.py). Xohlasangiz oʻzingizniki bilan almashtiring." },
    availability: "Sentinel-2 L2A sahnalari har 5 kunda; bulutli kunlar tufayli oynada bir nechta sahna boʻlishi mumkin — mavjudligini qidiruv natijasi koʻrsatadi.",
    theory: [
      { id: "ix-ndvi", label: "NDVI" },
      { id: "asos-imzo", label: "Spektral imzo" },
      { id: "lab-4", label: "Lab: spektral indekslar" },
    ],
    cautions: [
      "Bu loyihada oʻzgarish yil davomida emas, bir mavsum ichida: farq koʻpincha ekinlar fenologiyasi (oʻsish, oʻrim) natijasidir, yer qoplami oʻzgarishi emas.",
      "Ekin turini faqat NDVI bilan aniqlab boʻlmaydi — dala maʼlumoti yoki koʻp sanali (time series) tahlil kerak.",
    ],
    questions: [
      { q: "Bahorda yuqori, yoz oxirida past NDVI li dala nimani anglatishi mumkin?", a: "Erta pishadigan ekin (masalan, kuzgi bugʻdoy) oʻrib olingan yoki dala sugʻorilmagan boʻlishi mumkin. Aniq xulosa uchun tabiiy rang kompoziti va qoʻshimcha sanalarni koʻring." },
      { q: "Nega bulut maskasidan keyin NDVI hisoblanadi?", a: "Bulut va uning soyasi NDVI ni sunʼiy ravishda pasaytiradi; maskalangan piksellar NaN boʻlib, maydon va oʻzgarish statistikasiga kirmaydi." },
    ],
  },
];

export const projectById = (id: string | null | undefined) => PROJECTS.find((p) => p.id === id);
