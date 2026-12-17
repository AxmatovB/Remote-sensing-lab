// MapLibre v6 worker fayli (maplibre-gl-worker.mjs) manzilini sozlash.
// MapLibre o'zi worker'ni `new URL("./maplibre-gl-worker.mjs", import.meta.url)` bilan topadi, lekin
// bundler (Turbopack/webpack) dinamik yo'lni ko'rmaydi va faylni nusxalamaydi. Shu sababli bu yerda
// statik `new URL(..., import.meta.url)` ishlatiladi — bundler faylni asset sifatida chiqaradi.
import { setWorkerUrl } from "maplibre-gl";

let done = false;
export function configureMaplibreWorker() {
  if (done) return;
  done = true;
  try {
    const url = new URL("../../../node_modules/maplibre-gl/dist/maplibre-gl-worker.mjs", import.meta.url);
    setWorkerUrl(url.href);
  } catch (e) {
    console.warn("[map] MapLibre worker manzilini sozlab bo'lmadi", e);
  }
}
