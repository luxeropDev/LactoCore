import type { Metadata, Viewport } from "next";
import { Inter } from "next/font/google";
import { cookies } from "next/headers";
import { DEFAULT_LANG, isLang, LANG_COOKIE, type Lang, msg, translate } from "@/i18n/core";
import { Providers } from "./providers";
import "./globals.css";

// cyrillic-ext covers the Kazakh letters ә ғ қ ң ө ұ ү һ і
const inter = Inter({ subsets: ["latin", "cyrillic", "cyrillic-ext"], variable: "--font-inter", display: "swap" });

/** UI language from the cookie set by the language switcher (server render matches the client — no flash). */
async function requestLang(): Promise<Lang> {
  const v = (await cookies()).get(LANG_COOKIE)?.value;
  return isLang(v) ? v : DEFAULT_LANG;
}

export async function generateMetadata(): Promise<Metadata> {
  const lang = await requestLang();
  return {
    title: { default: translate(lang, msg("LactoCore — цифровой паспорт КРС")), template: "%s · LactoCore" },
    description: translate(
      lang,
      msg("Единая платформа учёта молочного стада: цифровые паспорта животных, история событий, контроль качества данных и аналитика."),
    ),
    icons: { icon: "/icon.svg" },
  };
}
export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: dark)", color: "#0b0c0e" },
    { media: "(prefers-color-scheme: light)", color: "#f5f5f7" },
  ],
  colorScheme: "dark light",
};

// Dark is the default; "system" follows the OS. Applied before first paint to avoid a flash.
const themeScript = `(function(){var t='dark';try{t=localStorage.getItem('lactocore-theme')||localStorage.getItem('boviid-theme')||'dark'}catch(e){}if(t!=='light'&&t!=='dark'&&t!=='system')t='dark';document.documentElement.setAttribute('data-theme',t)})()`;

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const lang = await requestLang();
  return (
    <html lang={lang} data-theme="dark" className={inter.variable} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body className="font-sans text-[14px]">
        <Providers lang={lang}>{children}</Providers>
      </body>
    </html>
  );
}
