"use client";
// Laboratoriyalar holati (alohida kichik Zustand store, localStorage'da saqlanadi).
// Asosiy store.ts ga tegmaslik uchun alohida: faol lab/qadam va bajarilgan qadamlar shu yerda.
// Bajarilgan qadamlar faqat foydalanuvchi "Bajardim" ni bosganda yoki shu qadamdagi vositaning
// vazifasi (job) haqiqatan muvaffaqiyatli tugaganda belgilanadi — natija raqamlari bu yerda saqlanmaydi.
import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";

export type LabPanel = "browser" | "sources" | "layers" | "toolbox" | "aoi" | "projects" | "pipeline" | "training";

export interface LabStep {
  id: string;            // barqaror id (progress kaliti)
  title: string;
  text: string;          // nima qilish kerak
  tool?: string;         // backend tool id (ish stantsiyasida shu vosita ochiladi)
  panel?: LabPanel;      // vositasiz qadam: ochiladigan chap panel
  mapTool?: "identify";  // xarita asbobi
  dialog?: "export";     // yuqori paneldagi dialog
  hint?: string;         // parametr bo'yicha tavsiya (natija emas)
  params?: Record<string, unknown>;   // vosita ochilganda formaga taklif qilinadigan parametrlar (store.toolPreset orqali)
}
export interface LabQuestion { q: string; a: string }
export interface Lab {
  n: number;
  title: string;
  goal: string;
  theory: { id: string; label: string }[];   // /learn sahifasidagi bo'lim langari
  needs?: string;
  steps: LabStep[];
  questions: LabQuestion[];
  example?: string;      // faqat hujjatlashtirilgan real sinov natijasi, "misol" deb belgilangan
}

export const stepKey = (lab: number, stepId: string) => `${lab}:${stepId}`;

/** Ish stantsiyasini lab qadami bilan ochadigan havola: /?lab=4&step=2&tool=indices.ndvi */
export function labHref(lab: Lab, stepIndex: number): string {
  const s = lab.steps[stepIndex];
  const q = new URLSearchParams({ lab: String(lab.n), step: String(stepIndex + 1) });
  if (s?.tool) q.set("tool", s.tool);
  if (s?.panel) q.set("panel", s.panel);
  if (s?.mapTool) q.set("maptool", s.mapTool);
  if (s?.dialog) q.set("dialog", s.dialog);
  return `/?${q.toString()}`;
}

interface LabsState {
  done: Record<string, true>;                     // "lab:stepId" -> bajarilgan
  active: { lab: number; step: number } | null;   // ish stantsiyasidagi faol lab (step: 0 dan)
  collapsed: boolean;                             // ish stantsiyasidagi yo'riqnoma yig'ilganmi
  setDone: (lab: number, stepId: string, v: boolean) => void;
  setActive: (a: { lab: number; step: number } | null) => void;
  setCollapsed: (v: boolean) => void;
  resetLab: (lab: number) => void;
}

export const useLabs = create<LabsState>()(
  persist(
    (set) => ({
      done: {},
      active: null,
      collapsed: false,
      setDone: (lab, stepId, v) => set((s) => {
        const k = stepKey(lab, stepId);
        const done = { ...s.done };
        if (v) done[k] = true; else delete done[k];
        return { done };
      }),
      setActive: (a) => set({ active: a, collapsed: false }),
      setCollapsed: (v) => set({ collapsed: v }),
      resetLab: (lab) => set((s) => ({ done: Object.fromEntries(Object.entries(s.done).filter(([k]) => !k.startsWith(`${lab}:`))) as Record<string, true> })),
    }),
    {
      name: "rslab.labs",
      version: 1,
      storage: createJSONStorage(() => localStorage),
      // SSR bilan gidratsiya nomuvofiqligini oldini olish: localStorage faqat mount'dan keyin o'qiladi
      skipHydration: true,
      partialize: (s) => ({ done: s.done, active: s.active, collapsed: s.collapsed }),
    },
  ),
);

let hydrating: Promise<void> | null = null;
/** localStorage dan tiklash — komponent mount bo'lganda chaqiriladi (useEffect ichida), bir marta. */
export function hydrateLabs(): Promise<void> {
  if (!hydrating) hydrating = Promise.resolve(useLabs.persist.rehydrate()).then(() => undefined);
  return hydrating;
}

export function labProgress(lab: Lab, done: Record<string, true>): { n: number; total: number } {
  return { n: lab.steps.filter((s) => done[stepKey(lab.n, s.id)]).length, total: lab.steps.length };
}
