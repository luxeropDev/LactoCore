"use client";

import { ToastProvider } from "@/components/ui/Toast";
import { I18nProvider, type Lang } from "@/i18n";
import { AuthProvider } from "@/lib/auth";

export function Providers({ lang, children }: { lang: Lang; children: React.ReactNode }) {
  return (
    <I18nProvider initialLang={lang}>
      <AuthProvider>
        <ToastProvider>{children}</ToastProvider>
      </AuthProvider>
    </I18nProvider>
  );
}
