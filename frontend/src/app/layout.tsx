import type { Metadata, Viewport } from "next";
import { Inter } from "next/font/google";
import { Providers } from "./providers";
import "./globals.css";

const inter = Inter({ subsets: ["latin", "cyrillic"], variable: "--font-inter", display: "swap" });

export const metadata: Metadata = {
  title: { default: "LactoCore — цифровой паспорт КРС", template: "%s · LactoCore" },
  description: "Единая платформа учёта молочного стада: цифровые паспорта животных, история событий, контроль качества данных и аналитика.",
  icons: { icon: "/icon.svg" },
};
export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: dark)", color: "#0b0c0e" },
    { media: "(prefers-color-scheme: light)", color: "#f5f5f7" },
  ],
  colorScheme: "dark light",
};

// Dark is the default; "system" follows the OS. Applied before first paint to avoid a flash.
const themeScript = `(function(){var t='dark';try{t=localStorage.getItem('lactocore-theme')||localStorage.getItem('boviid-theme')||'dark'}catch(e){}if(t!=='light'&&t!=='dark'&&t!=='system')t='dark';document.documentElement.setAttribute('data-theme',t)})()`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ru" data-theme="dark" className={inter.variable} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body className="font-sans text-[14px]">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
