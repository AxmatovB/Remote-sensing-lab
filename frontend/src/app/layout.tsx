import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Remote Sensing Lab",
  description: "Remote sensing & GIS workstation · Masofadan zondlash va GIS ish stansiyasi · Станция дистанционного зондирования и ГИС",
};

// Mavzu (light/dark) birinchi chizishdan oldin qo'llanadi — miltillash bo'lmasligi uchun.
const themeScript = `try{var s=JSON.parse(localStorage.getItem('rslab.ui')||'{}');var t=s.theme||'dark';if(t==='dark')document.documentElement.classList.add('dark');}catch(e){document.documentElement.classList.add('dark');}`;

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="uz" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body className="antialiased">{children}</body>
    </html>
  );
}
