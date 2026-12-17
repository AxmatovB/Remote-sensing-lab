// Geodezik hisoblashlar (WGS84 ellipsoidi) — sof funksiyalar, tashqi bog'liqliksiz.
//
// Usullar va aniqlik:
//  * Masofa / perimetr / chiziq uzunligi — Vincenty (1975) teskari masalasi WGS84 ellipsoidida.
//    Aniqlik ~0.5 mm (ellipsoid bo'ylab geodezik masofa). Deyarli antipodal nuqtalarda iteratsiya
//    yaqinlashmasa, o'rtacha radiusli sferada haversine'ga o'tiladi (xato < 0.5%).
//    Manba: T. Vincenty, "Direct and Inverse Solutions of Geodesics on the Ellipsoid with application
//    of nested equations", Survey Review XXIII(176), 1975.
//  * Maydon — WGS84 ellipsoidini authalic (teng maydonli) sferaga akslantirish (kenglik → authalic
//    kenglik β, radius R_q = 6 371 007.18 m), so'ng shu sferada aniq sferik ortiqlik (spherical excess)
//    formulasi. Akslantirish teng maydonli, shuning uchun yagona farq — qirralar talqini
//    (authalic sferadagi katta doira vs ellipsoiddagi geodezik). Qirralari ~100 km dan qisqa
//    poligonlar uchun Karney (GeographicLib) ellipsoidal natijasidan farqi < 0.01%.
//    Manbalar: J.P. Snyder, "Map Projections — A Working Manual", USGS PP 1395 (1987), 3-11..3-18
//    (authalic latitude); C.F.F. Karney, "Algorithms for geodesics", J. Geodesy 87 (2013) (sferik
//    ortiqlik formulasi, eq. 59–60).
//    Taqqoslash: turf.area() radiusi 6 378 137 m bo'lgan sferadan foydalanadi va O'zbekiston
//    kengliklarida ~0.5% ortiq maydon beradi; shu sababli bu yerda u ishlatilmaydi.
//  * Doira — Vincenty to'g'ri masalasi bilan markazdan berilgan azimutlarda radius (metr) bo'yicha
//    nuqtalar (sukut bo'yicha 64 ta uch) — haqiqiy geodezik doira poligoni.

export const WGS84_A = 6378137.0;
export const WGS84_F = 1 / 298.257223563;
export const WGS84_B = WGS84_A * (1 - WGS84_F);
const E2 = WGS84_F * (2 - WGS84_F);
const E = Math.sqrt(E2);
/** IUGG o'rtacha radius (R1 = (2a+b)/3) */
export const MEAN_RADIUS = (2 * WGS84_A + WGS84_B) / 3;

const toRad = (d: number) => (d * Math.PI) / 180;
const toDeg = (r: number) => (r * 180) / Math.PI;

export type LonLat = [number, number] | number[];

// ---------------------------------------------------------------- Vincenty teskari masalasi

export interface InverseResult { distance: number; azimuth1: number; azimuth2: number; converged: boolean }

/** Ikki nuqta orasidagi geodezik masofa (metr) va azimutlar (daraja), WGS84. */
export function vincentyInverse(p1: LonLat, p2: LonLat): InverseResult {
  const a = WGS84_A, b = WGS84_B, f = WGS84_F;
  const L = toRad(normLonDiff(p2[0] - p1[0]));
  const U1 = Math.atan((1 - f) * Math.tan(toRad(p1[1])));
  const U2 = Math.atan((1 - f) * Math.tan(toRad(p2[1])));
  const sinU1 = Math.sin(U1), cosU1 = Math.cos(U1), sinU2 = Math.sin(U2), cosU2 = Math.cos(U2);
  if (p1[0] === p2[0] && p1[1] === p2[1]) return { distance: 0, azimuth1: 0, azimuth2: 0, converged: true };

  let lambda = L, lambdaP: number, iter = 0;
  let sinSigma = 0, cosSigma = 0, sigma = 0, cosSqAlpha = 0, cos2SigmaM = 0, sinLambda = 0, cosLambda = 0;
  do {
    sinLambda = Math.sin(lambda); cosLambda = Math.cos(lambda);
    sinSigma = Math.sqrt((cosU2 * sinLambda) ** 2 + (cosU1 * sinU2 - sinU1 * cosU2 * cosLambda) ** 2);
    if (sinSigma === 0) return { distance: 0, azimuth1: 0, azimuth2: 0, converged: true };
    cosSigma = sinU1 * sinU2 + cosU1 * cosU2 * cosLambda;
    sigma = Math.atan2(sinSigma, cosSigma);
    const sinAlpha = (cosU1 * cosU2 * sinLambda) / sinSigma;
    cosSqAlpha = 1 - sinAlpha * sinAlpha;
    cos2SigmaM = cosSqAlpha !== 0 ? cosSigma - (2 * sinU1 * sinU2) / cosSqAlpha : 0; // ekvator chizig'i
    const C = (f / 16) * cosSqAlpha * (4 + f * (4 - 3 * cosSqAlpha));
    lambdaP = lambda;
    lambda = L + (1 - C) * f * sinAlpha * (sigma + C * sinSigma * (cos2SigmaM + C * cosSigma * (-1 + 2 * cos2SigmaM * cos2SigmaM)));
  } while (Math.abs(lambda - lambdaP) > 1e-12 && ++iter < 200);

  if (iter >= 200) {
    // Deyarli antipodal holat — sferik zaxira
    const d = haversine(p1, p2);
    return { distance: d, azimuth1: NaN, azimuth2: NaN, converged: false };
  }
  const uSq = (cosSqAlpha * (a * a - b * b)) / (b * b);
  const A = 1 + (uSq / 16384) * (4096 + uSq * (-768 + uSq * (320 - 175 * uSq)));
  const B = (uSq / 1024) * (256 + uSq * (-128 + uSq * (74 - 47 * uSq)));
  const deltaSigma = B * sinSigma * (cos2SigmaM + (B / 4) * (cosSigma * (-1 + 2 * cos2SigmaM * cos2SigmaM) -
    (B / 6) * cos2SigmaM * (-3 + 4 * sinSigma * sinSigma) * (-3 + 4 * cos2SigmaM * cos2SigmaM)));
  const s = b * A * (sigma - deltaSigma);
  const az1 = Math.atan2(cosU2 * sinLambda, cosU1 * sinU2 - sinU1 * cosU2 * cosLambda);
  const az2 = Math.atan2(cosU1 * sinLambda, -sinU1 * cosU2 + cosU1 * sinU2 * cosLambda);
  return { distance: s, azimuth1: (toDeg(az1) + 360) % 360, azimuth2: (toDeg(az2) + 360) % 360, converged: true };
}

/** Sferadagi (o'rtacha radius) haversine masofa — faqat zaxira uchun. */
export function haversine(p1: LonLat, p2: LonLat, R = MEAN_RADIUS): number {
  const dLat = toRad(p2[1] - p1[1]);
  const dLon = toRad(normLonDiff(p2[0] - p1[0]));
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(p1[1])) * Math.cos(toRad(p2[1])) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
}

// ---------------------------------------------------------------- Vincenty to'g'ri masalasi

/** Boshlang'ich nuqtadan azimut (daraja) va masofa (metr) bo'yicha yangi nuqta, WGS84. */
export function vincentyDirect(p: LonLat, azimuthDeg: number, distanceM: number): [number, number] {
  const a = WGS84_A, b = WGS84_B, f = WGS84_F;
  const alpha1 = toRad(azimuthDeg);
  const sinAlpha1 = Math.sin(alpha1), cosAlpha1 = Math.cos(alpha1);
  const tanU1 = (1 - f) * Math.tan(toRad(p[1]));
  const cosU1 = 1 / Math.sqrt(1 + tanU1 * tanU1), sinU1 = tanU1 * cosU1;
  const sigma1 = Math.atan2(tanU1, cosAlpha1);
  const sinAlpha = cosU1 * sinAlpha1;
  const cosSqAlpha = 1 - sinAlpha * sinAlpha;
  const uSq = (cosSqAlpha * (a * a - b * b)) / (b * b);
  const A = 1 + (uSq / 16384) * (4096 + uSq * (-768 + uSq * (320 - 175 * uSq)));
  const B = (uSq / 1024) * (256 + uSq * (-128 + uSq * (74 - 47 * uSq)));
  let sigma = distanceM / (b * A), sigmaP: number, iter = 0;
  let cos2SigmaM = 0, sinSigma = 0, cosSigma = 0;
  do {
    cos2SigmaM = Math.cos(2 * sigma1 + sigma);
    sinSigma = Math.sin(sigma); cosSigma = Math.cos(sigma);
    const deltaSigma = B * sinSigma * (cos2SigmaM + (B / 4) * (cosSigma * (-1 + 2 * cos2SigmaM * cos2SigmaM) -
      (B / 6) * cos2SigmaM * (-3 + 4 * sinSigma * sinSigma) * (-3 + 4 * cos2SigmaM * cos2SigmaM)));
    sigmaP = sigma;
    sigma = distanceM / (b * A) + deltaSigma;
  } while (Math.abs(sigma - sigmaP) > 1e-12 && ++iter < 200);
  const tmp = sinU1 * sinSigma - cosU1 * cosSigma * cosAlpha1;
  const lat2 = Math.atan2(sinU1 * cosSigma + cosU1 * sinSigma * cosAlpha1, (1 - f) * Math.sqrt(sinAlpha * sinAlpha + tmp * tmp));
  const lambda = Math.atan2(sinSigma * sinAlpha1, cosU1 * cosSigma - sinU1 * sinSigma * cosAlpha1);
  const C = (f / 16) * cosSqAlpha * (4 + f * (4 - 3 * cosSqAlpha));
  const L = lambda - (1 - C) * f * sinAlpha * (sigma + C * sinSigma * (cos2SigmaM + C * cosSigma * (-1 + 2 * cos2SigmaM * cos2SigmaM)));
  return [normLon(p[0] + toDeg(L)), toDeg(lat2)];
}

// ---------------------------------------------------------------- uzunlik / perimetr

/** Chiziq (koordinatalar ro'yxati) geodezik uzunligi, metr. */
export function geodesicLength(coords: LonLat[]): number {
  let s = 0;
  for (let i = 1; i < coords.length; i++) s += vincentyInverse(coords[i - 1], coords[i]).distance;
  return s;
}

/** Halqa perimetri (yopilmagan bo'lsa ham yopib hisoblanadi), metr. */
export function ringPerimeter(ring: LonLat[]): number {
  if (ring.length < 2) return 0;
  const closed = samePt(ring[0], ring[ring.length - 1]) ? ring : [...ring, ring[0]];
  return geodesicLength(closed);
}

// ---------------------------------------------------------------- maydon (authalic sfera)

const QP = authalicQ(Math.PI / 2);
/** WGS84 authalic radius R_q ≈ 6 371 007.181 m */
export const AUTHALIC_RADIUS = WGS84_A * Math.sqrt(QP / 2);

function authalicQ(phi: number): number {
  const s = Math.sin(phi);
  return (1 - E2) * (s / (1 - E2 * s * s) - (1 / (2 * E)) * Math.log((1 - E * s) / (1 + E * s)));
}

/** Geodezik kenglik (radian) → authalic kenglik β (radian). */
export function authalicLatitude(phi: number): number {
  const r = authalicQ(phi) / QP;
  return Math.asin(Math.max(-1, Math.min(1, r)));
}

/** Halqa maydoni, m² (ishorasiz). */
export function ringArea(ring: LonLat[]): number {
  const n = ring.length;
  if (n < 3) return 0;
  const pts = samePt(ring[0], ring[n - 1]) ? ring.slice(0, -1) : ring;
  if (pts.length < 3) return 0;
  let sum = 0;
  for (let i = 0; i < pts.length; i++) {
    const p1 = pts[i], p2 = pts[(i + 1) % pts.length];
    const b1 = authalicLatitude(toRad(p1[1]));
    const b2 = authalicLatitude(toRad(p2[1]));
    const dl = toRad(normLonDiff(p2[0] - p1[0]));
    const t1 = Math.tan(b1 / 2), t2 = Math.tan(b2 / 2);
    // Karney (2013) eq. 60: qirra va ekvator orasidagi sferik ortiqlik
    sum += 2 * Math.atan2(Math.tan(dl / 2) * (t1 + t2), 1 + t1 * t2);
  }
  const sphere = 4 * Math.PI;
  let excess = Math.abs(sum);
  if (excess > sphere / 2) excess = sphere - excess; // qutbni o'rab olmagan kichik tomon
  return excess * AUTHALIC_RADIUS * AUTHALIC_RADIUS;
}

/** Polygon (tashqi halqa minus teshiklar) maydoni, m². */
export function polygonArea(rings: LonLat[][]): number {
  if (!rings.length) return 0;
  let a = ringArea(rings[0]);
  for (let i = 1; i < rings.length; i++) a -= ringArea(rings[i]);
  return Math.max(0, a);
}

/** Polygon perimetri (barcha halqalar), metr. */
export function polygonPerimeter(rings: LonLat[][]): number {
  return rings.reduce((s, r) => s + ringPerimeter(r), 0);
}

type PolyLike = { type: "Polygon"; coordinates: number[][][] } | { type: "MultiPolygon"; coordinates: number[][][][] };

/** Polygon yoki MultiPolygon maydoni (m²) va perimetri (m). */
export function measurePolygonGeometry(g: PolyLike): { areaM2: number; perimeterM: number } {
  const polys = g.type === "Polygon" ? [g.coordinates] : g.coordinates;
  let areaM2 = 0, perimeterM = 0;
  for (const p of polys) { areaM2 += polygonArea(p); perimeterM += polygonPerimeter(p); }
  return { areaM2, perimeterM };
}

// ---------------------------------------------------------------- geodezik doira

/** Markaz va radius (metr) bo'yicha geodezik doira poligoni (yopiq halqa, steps ta uch). */
export function geodesicCircle(center: LonLat, radiusM: number, steps = 64): { type: "Polygon"; coordinates: number[][][] } {
  const ring: number[][] = [];
  for (let i = 0; i < steps; i++) {
    // soat strelkasiga teskari tartib (GeoJSON RFC 7946 tashqi halqa)
    const az = 360 - (360 * i) / steps;
    ring.push(vincentyDirect(center, az % 360, radiusM));
  }
  ring.push([...ring[0]]);
  return { type: "Polygon", coordinates: [ring] };
}

/**
 * Chiziqni geodezik bo'ylab zichlashtirish (xaritada egri geodezikni to'g'ri ko'rsatish uchun):
 * har bir qirra maxSegM dan uzun bo'lsa, oraliq nuqtalar Vincenty to'g'ri masalasi bilan qo'shiladi.
 */
export function densifyGeodesic(coords: LonLat[], maxSegM = 20000): number[][] {
  if (coords.length < 2) return coords.map((c) => [c[0], c[1]]);
  const out: number[][] = [[coords[0][0], coords[0][1]]];
  for (let i = 1; i < coords.length; i++) {
    const a = coords[i - 1], b = coords[i];
    const inv = vincentyInverse(a, b);
    const n = Math.min(256, Math.floor(inv.distance / maxSegM));
    if (n > 0 && inv.converged) {
      for (let k = 1; k <= n; k++) out.push(vincentyDirect(a, inv.azimuth1, (inv.distance * k) / (n + 1)));
    }
    out.push([b[0], b[1]]);
  }
  return out;
}

// ---------------------------------------------------------------- yordamchilar

export function normLon(lon: number): number {
  let l = ((lon + 180) % 360 + 360) % 360 - 180;
  if (l === -180 && lon > 0) l = 180;
  return l;
}
function normLonDiff(d: number): number {
  let x = d % 360;
  if (x > 180) x -= 360;
  if (x < -180) x += 360;
  return x;
}
function samePt(a: LonLat, b: LonLat) { return a[0] === b[0] && a[1] === b[1]; }
