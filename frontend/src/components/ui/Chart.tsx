"use client";
import { tr } from "@/lib/i18n";
// Yengil ECharts o'rami: kutubxona faqat brauzerda dinamik yuklanadi.
import { useEffect, useMemo, useRef } from "react";
import type { EChartsOption } from "echarts";
import { useApp } from "@/lib/store";

export function Chart({ option, height = 180 }: { option: EChartsOption; height?: number }) {
  const el = useRef<HTMLDivElement>(null);
  const theme = useApp((s) => s.theme);
  useEffect(() => {
    let disposed = false;
    let chart: { setOption: (o: EChartsOption) => void; dispose: () => void; resize: () => void } | null = null;
    let ro: ResizeObserver | null = null;
    import("echarts").then((echarts) => {
      if (disposed || !el.current) return;
      try {
        chart = echarts.init(el.current, theme === "dark" ? "dark" : undefined, { renderer: "canvas" });
        const base: EChartsOption = { backgroundColor: "transparent", textStyle: { fontSize: 11 }, animation: false };
        chart.setOption({ ...base, ...option });
        ro = new ResizeObserver(() => { try { chart?.resize(); } catch { /* canvas yo'q */ } });
        ro.observe(el.current);
      } catch {
        // Canvas qo'llab-quvvatlanmasa grafik chizilmaydi; jadvaldagi raqamlar baribir ko'rinadi.
        if (el.current) el.current.textContent = tr("Grafikni chizib bo'lmadi (canvas qo'llab-quvvatlanmaydi).");
      }
    }).catch(() => {
      if (!disposed && el.current) el.current.textContent = tr("Grafik kutubxonasini yuklab bo'lmadi.");
    });
    return () => { disposed = true; ro?.disconnect(); chart?.dispose(); };
  }, [option, theme]);
  return <div ref={el} style={{ height, width: "100%" }} />;
}

/** {counts, edges} gistogrammasi uchun tayyor variant. */
export function HistogramChart({ counts, edges, height = 150, color }: { counts: number[]; edges: number[]; height?: number; color?: string }) {
  const option = useMemo<EChartsOption>(() => {
    const cats = counts.map((_, i) => ((edges[i] + edges[i + 1]) / 2));
    return {
    grid: { left: 44, right: 8, top: 8, bottom: 22 },
    tooltip: { trigger: "axis", valueFormatter: (v) => String(v) },
    xAxis: { type: "category", data: cats.map((c) => Number(c.toPrecision(3))), axisLabel: { fontSize: 10 } },
    yAxis: { type: "value", axisLabel: { fontSize: 10 }, splitLine: { lineStyle: { opacity: 0.3 } } },
    series: [{ type: "bar", data: counts, barCategoryGap: "5%", itemStyle: { color: color ?? "#5b8fc7" } }],
    };
  }, [counts, edges, color]);
  return <Chart option={option} height={height} />;
}
