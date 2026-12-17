"use client";
// "Real loyihalar" holati (alohida kichik Zustand store, localStorage'da saqlanadi — labs.ts bilan bir xil uslub).
// Bu yerda faqat foydalanuvchi tanlovlari saqlanadi: faol loyiha, joriy qadam, A/B davr uchun tanlangan sahnalar.
// Natija raqamlari saqlanmaydi — ular foydalanuvchi ishga tushirgan vazifalar (jobs) hisobotida.
import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";

export type PeriodKey = "A" | "B";

/** Ma'lumot manbalari paneliga uzatiladigan qidiruv sozlamasi (nonce — har safar yangi, panel qayta qo'llaydi). */
export interface SearchPreset { collection: string; start: string; end: string; maxCloud: number; append: boolean; nonce: number }

interface ProjectsState {
  active: string | null;                       // loyiha id
  step: number;
  scenes: Partial<Record<PeriodKey, string>>;  // davr → sahna id (foydalanuvchi belgilagan)
  collapsed: boolean;
  searchPreset: SearchPreset | null;           // saqlanmaydi (faqat sessiya)
  setActive: (id: string | null) => void;
  setStep: (n: number) => void;
  setScene: (k: PeriodKey, sceneId: string | null) => void;
  setCollapsed: (v: boolean) => void;
  setSearchPreset: (p: Omit<SearchPreset, "nonce">) => void;
}

export const useProjects = create<ProjectsState>()(
  persist(
    (set) => ({
      active: null,
      step: 0,
      scenes: {},
      collapsed: false,
      searchPreset: null,
      setActive: (id) => set((s) => (id === s.active ? { collapsed: false } : { active: id, step: 0, scenes: {}, collapsed: false })),
      setStep: (n) => set({ step: n }),
      setScene: (k, sceneId) => set((s) => {
        const scenes = { ...s.scenes };
        if (sceneId) scenes[k] = sceneId; else delete scenes[k];
        return { scenes };
      }),
      setCollapsed: (v) => set({ collapsed: v }),
      setSearchPreset: (p) => set({ searchPreset: { ...p, nonce: Date.now() } }),
    }),
    {
      name: "rslab.projects",
      version: 1,
      storage: createJSONStorage(() => localStorage),
      skipHydration: true,
      partialize: (s) => ({ active: s.active, step: s.step, scenes: s.scenes, collapsed: s.collapsed }),
    },
  ),
);

let hydrating: Promise<void> | null = null;
export function hydrateProjects(): Promise<void> {
  if (!hydrating) hydrating = Promise.resolve(useProjects.persist.rehydrate()).then(() => undefined);
  return hydrating;
}

/** Ish stantsiyasini loyiha bilan ochadigan havola: /?project=aral-sea */
export const projectHref = (id: string) => `/?project=${encodeURIComponent(id)}`;
