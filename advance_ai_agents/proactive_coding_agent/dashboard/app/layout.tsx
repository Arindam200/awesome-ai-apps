import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import type { ReactNode } from "react";
import { ICON_SPRITE } from "@/components/icon-sprite";
import { THEME_KEY } from "@/components/ThemeSwitch";
import "./globals.css";

// Downloaded once at build time and served from this app; no request to Google at runtime.
const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "Proactive Coding Agent",
  description: "What the proactive coding agent has been doing in your repo: runs, results and cost.",
};

// Runs before first paint so a saved light theme does not flash dark.
const themeScript = `try{var t=localStorage.getItem(${JSON.stringify(THEME_KEY)});if(t==="light"||t==="dark")document.documentElement.dataset.theme=t}catch(e){}`;

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" data-theme="dark" className={`${geistSans.variable} ${geistMono.variable}`} suppressHydrationWarning>
      <body>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
        {/* Built from the runeicons package by scripts/build-icons.mjs, never from run data. */}
        <div dangerouslySetInnerHTML={{ __html: ICON_SPRITE }} />
        {children}
      </body>
    </html>
  );
}
