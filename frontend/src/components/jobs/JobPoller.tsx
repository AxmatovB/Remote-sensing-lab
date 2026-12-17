"use client";
import { tr, tx } from "@/lib/i18n";
// Yagona poller: faol (queued/running) job'larni har 1.5 s da yangilaydi, faol job qolmasa to'xtaydi.
// Bir vaqtda bir nechta job qo'llab-quvvatlanadi. Tugagan va autoAdd belgilangan job natijasi xaritaga qo'shiladi.
import { useEffect } from "react";
import { api } from "@/lib/api";
import { useApp } from "@/lib/store";
import { addJobOutputsToMap, isActive, toolName } from "./actions";

export function JobPoller() {
  const activeKey = useApp((s) => s.jobs.filter(isActive).map((j) => j.id).sort().join(","));

  useEffect(() => {
    if (!activeKey) return;
    let stop = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const tick = async () => {
      const ids = activeKey.split(",");
      await Promise.all(ids.map(async (id) => {
        try {
          const j = await api.job(id);
          if (stop) return;
          const st = useApp.getState();
          st.upsertJob(j);
          if (!isActive(j)) {
            const auto = st.autoAddJobs[j.id];
            if (auto) {
              useApp.setState((s) => { const a = { ...s.autoAddJobs }; delete a[j.id]; return { autoAddJobs: a }; });
            }
            if (j.status === "done") {
              if (auto) {
                const n = await addJobOutputsToMap(j);
                st.toast("success", n ? tr("{0}: tayyor, {1} ta natija xaritaga qo'shildi.", [toolName(j.tool_id), n]) : tr("{0}: tayyor.", [toolName(j.tool_id)]));
              } else {
                st.toast("success", tr("{0}: tayyor.", [toolName(j.tool_id)]));
              }
            } else if (j.status === "failed") {
              st.toast("error", `${toolName(j.tool_id)}: ${j.error ? tx(j.error) : tr("xato")}`);
            }
          }
        } catch {
          // Tarmoq xatosi: backendOnline=false bo'ladi, keyingi siklda qayta urinamiz.
        }
      }));
      if (!stop) timer = setTimeout(tick, 1500);
    };
    timer = setTimeout(tick, 1500);
    return () => { stop = true; if (timer) clearTimeout(timer); };
  }, [activeKey]);

  return null;
}
