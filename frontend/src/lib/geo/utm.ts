import { tr } from "@/lib/i18n";
// UTM zonasi, EPSG kodi va WGS84 → UTM to'g'ri akslantirish (sof funksiyalar).
//
// Akslantirish: Krüger qatorlari (n^6 tartibgacha), Karney (2011) "Transverse Mercator with an
// accuracy of a few nanometers", J. Geodesy 85:475–485. Zona ichida aniqlik < 1 mm.
// Zona qoidalari: NGA/DMA TM 8358.2 — Norvegiya (32V) va Svalbard (31X–37X) istisnolari bilan.
// EPSG: WGS 84 / UTM zone NN N = 326NN, S = 327NN.

const A = 6378137.0;
const F = 1 / 298.257223563;
const K0 = 0.9996;

/** Uzunlik/kenglik bo'yicha UTM zona raqami (1..60), istisnolar bilan. */
export function utmZone(lon: number, lat: number): number {
  let l = ((lon + 180) % 360 + 360) % 360 - 180;
  if (l === 180) l = -180;
  let zone = Math.floor((l + 180) / 6) + 1;
  if (zone > 60) zone = 60;
  // Norvegiya: 56°–64°N, 3°–12°E → 32
  if (lat >= 56 && lat < 64 && l >= 3 && l < 12) zone = 32;
  // Svalbard: 72°–84°N
  if (lat >= 72 && lat < 84) {
    if (l >= 0 && l < 9) zone = 31;
    else if (l >= 9 && l < 21) zone = 33;
    else if (l >= 21 && l < 33) zone = 35;
    else if (l >= 33 && l < 42) zone = 37;
  }
  return zone;
}

/** Tavsiya etilgan UTM EPSG kodi (masalan Toshkent → "EPSG:32642"). */
export function utmEpsg(lon: number, lat: number): string {
  const z = utmZone(lon, lat);
  return `EPSG:${lat >= 0 ? 326 : 327}${String(z).padStart(2, "0")}`;
}

export interface UtmCoord { zone: number; hemisphere: "N" | "S"; easting: number; northing: number; epsg: string; convergence: number; scale: number }

/** WGS84 lon/lat (daraja) → UTM (metr). zone berilmasa avtomatik tanlanadi. */
export function toUtm(lon: number, lat: number, zoneOverride?: number): UtmCoord {
  if (!(lat >= -80 && lat <= 84)) throw new Error(tr("UTM faqat 80°S–84°N oralig'ida aniqlangan"));
  const zone = zoneOverride ?? utmZone(lon, lat);
  const lon0 = ((zone - 1) * 6 - 180 + 3) * (Math.PI / 180);
  const phi = (lat * Math.PI) / 180;
  const lam = (lon * Math.PI) / 180 - lon0;

  const e = Math.sqrt(F * (2 - F));
  const n = F / (2 - F);
  const n2 = n * n, n3 = n2 * n, n4 = n3 * n, n5 = n4 * n, n6 = n5 * n;
  const Arect = (A / (1 + n)) * (1 + n2 / 4 + n4 / 64 + n6 / 256);
  const alpha = [
    0,
    (1 / 2) * n - (2 / 3) * n2 + (5 / 16) * n3 + (41 / 180) * n4 - (127 / 288) * n5 + (7891 / 37800) * n6,
    (13 / 48) * n2 - (3 / 5) * n3 + (557 / 1440) * n4 + (281 / 630) * n5 - (1983433 / 1935360) * n6,
    (61 / 240) * n3 - (103 / 140) * n4 + (15061 / 26880) * n5 + (167603 / 181440) * n6,
    (49561 / 161280) * n4 - (179 / 168) * n5 + (6601661 / 7257600) * n6,
    (34729 / 80640) * n5 - (3418889 / 1995840) * n6,
    (212378941 / 319334400) * n6,
  ];

  const cosLam = Math.cos(lam), sinLam = Math.sin(lam), tanLam = Math.tan(lam);
  const tau = Math.tan(phi);
  const sigma = Math.sinh(e * Math.atanh((e * tau) / Math.sqrt(1 + tau * tau)));
  const tauP = tau * Math.sqrt(1 + sigma * sigma) - sigma * Math.sqrt(1 + tau * tau);
  const xiP = Math.atan2(tauP, cosLam);
  const etaP = Math.asinh(sinLam / Math.sqrt(tauP * tauP + cosLam * cosLam));

  let xi = xiP, eta = etaP;
  for (let j = 1; j <= 6; j++) {
    xi += alpha[j] * Math.sin(2 * j * xiP) * Math.cosh(2 * j * etaP);
    eta += alpha[j] * Math.cos(2 * j * xiP) * Math.sinh(2 * j * etaP);
  }
  let x = K0 * Arect * eta;
  let y = K0 * Arect * xi;

  // meridian yaqinlashuvi (convergence) va masshtab koeffitsienti (k)
  let pP = 1, qP = 0;
  for (let j = 1; j <= 6; j++) {
    pP += 2 * j * alpha[j] * Math.cos(2 * j * xiP) * Math.cosh(2 * j * etaP);
    qP += 2 * j * alpha[j] * Math.sin(2 * j * xiP) * Math.sinh(2 * j * etaP);
  }
  const gammaP = Math.atan((tauP / Math.sqrt(1 + tauP * tauP)) * tanLam);
  const gammaPP = Math.atan2(qP, pP);
  const gamma = gammaP + gammaPP;
  const sinPhi = Math.sin(phi);
  const kP = (Math.sqrt(1 - e * e * sinPhi * sinPhi) * Math.sqrt(1 + tau * tau)) / Math.sqrt(tauP * tauP + cosLam * cosLam);
  const kPP = (Arect / A) * Math.sqrt(pP * pP + qP * qP);
  const k = K0 * kP * kPP;

  x += 500000;
  if (y < 0) y += 10000000;
  const hemisphere = lat >= 0 ? "N" : "S";
  return {
    zone, hemisphere, easting: x, northing: y,
    epsg: `EPSG:${hemisphere === "N" ? 326 : 327}${String(zone).padStart(2, "0")}`,
    convergence: (gamma * 180) / Math.PI, scale: k,
  };
}
