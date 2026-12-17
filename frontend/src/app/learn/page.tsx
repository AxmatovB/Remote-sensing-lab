import type { Metadata } from "next";
import { LearnPage } from "@/components/learn/LearnPage";
import { LocaleRoot } from "@/components/layout/LocaleRoot";

export const metadata: Metadata = { title: "Oʻrganish — Remote Sensing Lab" };

export default function Page() {
  return <LocaleRoot><LearnPage /></LocaleRoot>;
}
