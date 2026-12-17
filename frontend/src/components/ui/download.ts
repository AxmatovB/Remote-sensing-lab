"use client";
// Brauzerda fayl yuklab berish (Blob) va CSV yasash yordamchilari. Ma'lumot faqat chaqiruvchidan keladi.

export function safeName(s: string, fallback = "fayl"): string {
  const n = s.replace(/[^\w.\-]+/g, "_").replace(/^_+|_+$/g, "");
  return n || fallback;
}

export function downloadText(filename: string, text: string, mime = "text/plain;charset=utf-8") {
  const blob = new Blob([text], { type: mime });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

export const downloadJson = (filename: string, data: unknown) =>
  downloadText(filename, JSON.stringify(data, null, 2), "application/json");

/** RFC 4180 CSV katagi: vergul, qo'shtirnoq yoki yangi qator bo'lsa qo'shtirnoq ichiga olinadi. */
export function csvCell(v: unknown): string {
  if (v === null || v === undefined) return "";
  const s = typeof v === "object" ? JSON.stringify(v) : String(v);
  return /[",\n\r;]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export const toCsv = (rows: unknown[][]): string => rows.map((r) => r.map(csvCell).join(",")).join("\n") + "\n";

/** Excel UTF-8 ni to'g'ri ochishi uchun BOM bilan. */
export const downloadCsv = (filename: string, rows: unknown[][]) =>
  downloadText(filename, "\ufeff" + toCsv(rows), "text/csv;charset=utf-8");
