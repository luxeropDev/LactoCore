import type { Metadata, Viewport } from "next";
import { Inter } from "next/font/google";
import { Providers } from "./providers";
import "./globals.css";

const inter = Inter({ subsets: ["latin", "cyrillic"], variable: "--font-inter", display: "swap" });

export const metadata: Metadata = {
  title: { default: "BoviID — цифровой паспорт КРС", template: "%s · BoviID" },
  description: "Единая платформа учёта молочного стада: цифровые паспорта животных, история событий, контроль качества данных и аналитика.",
  icons: { icon: "/icon.svg" },
};
export const viewport: Viewport = { themeColor: [{ media: "(prefers-color-scheme: dark)", color: "#111213" }, { color: "#f4f4f1" }] };

const themeScript = `try{var t=localStorage.getItem('boviid-theme');if(t)document.documentElement.setAttribute('data-theme',t)}catch(e){}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ru" className={inter.variable} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body className="font-sans text-[14px]">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
