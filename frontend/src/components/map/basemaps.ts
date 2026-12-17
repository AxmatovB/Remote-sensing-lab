// Asos xaritalar (basemap). Hammasi XYZ raster tile; atributsiya majburiy va to'g'ri ko'rsatiladi.
import type { RasterSourceSpecification } from "maplibre-gl";

export type BasemapId = "osm" | "esri" | "s2cloudless" | "none";

export interface BasemapDef {
  id: BasemapId;
  label: string;
  short: string;
  source: RasterSourceSpecification;
  note: string;
}

export const BASEMAPS: BasemapDef[] = [
  {
    id: "osm",
    label: "OpenStreetMap",
    short: "OSM",
    note: "OpenStreetMap standart xaritasi (ODbL). tile.openstreetmap.org foydalanish siyosatiga rioya qiling.",
    source: {
      type: "raster",
      tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
      tileSize: 256,
      maxzoom: 19,
      attribution: '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors',
    },
  },
  {
    id: "esri",
    label: "Esri World Imagery (sun'iy yo'ldosh)",
    short: "Esri",
    note: "Esri World Imagery — turli manbalardan yig'ilgan yuqori aniqlikdagi tasvirlar; sanasi joyga qarab farq qiladi.",
    source: {
      type: "raster",
      tiles: ["https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"],
      tileSize: 256,
      maxzoom: 19,
      attribution: "Tiles © Esri — Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community",
    },
  },
  {
    id: "s2cloudless",
    label: "Sentinel-2 cloudless 2020 (EOX)",
    short: "S2 2020",
    // EOX "Sentinel-2 cloudless" 2020 mozaikasi, 10 m. Litsenziya: CC BY-NC-SA 4.0 (2018+ versiyalar —
    // faqat notijorat foydalanish; tijorat uchun EOX bilan kelishish kerak). Manba: https://s2maps.eu
    note: "EOX Sentinel-2 cloudless 2020 mozaikasi (10 m). Litsenziya CC BY-NC-SA 4.0 — faqat notijorat maqsadda.",
    source: {
      type: "raster",
      tiles: ["https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2020_3857/default/g/{z}/{y}/{x}.jpg"],
      tileSize: 256,
      maxzoom: 15,
      attribution:
        '<a href="https://s2maps.eu" target="_blank" rel="noopener">Sentinel-2 cloudless 2020</a> by EOX IT Services GmbH (Contains modified Copernicus Sentinel data 2020), CC BY-NC-SA 4.0',
    },
  },
];

// "none" — asos xaritasiz (internet yo'q yoki tile serveri bloklangan bo'lsa ham qatlamlar toza ko'rinadi).
export const NO_BASEMAP = { id: "none" as const, label: "Asos xaritasiz (oflayn)", short: "Yo'q", note: "Asos xarita yuklanmaydi — faqat qatlamlar ko'rinadi. Internet bo'lmaganda foydali." };

export const basemapById = (id: BasemapId) => BASEMAPS.find((b) => b.id === id) ?? BASEMAPS[0];
