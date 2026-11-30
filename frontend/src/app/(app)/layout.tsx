"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import { BrandMark } from "@/components/shell/Brand";
import { NAV } from "@/components/shell/nav";
import { Shell } from "@/components/shell/Shell";
import { Empty } from "@/components/ui/States";
import { Lock } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/i18n";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const { t } = useI18n();
  const { user, loading, can } = useAuth();
  const router = useRouter();
  const path = usePathname();
  useEffect(() => {
    if (!loading && !user) router.replace(`/login?next=${encodeURIComponent(path)}`);
  }, [loading, user, router, path]);
  if (loading || !user)
    return (
      <div className="flex min-h-screen items-center justify-center">
        <div className="animate-pulse">
          <BrandMark size={36} />
        </div>
      </div>
    );
  // Client-side route guard mirrors backend permissions (the API enforces them independently).
  const item = NAV.flatMap((g) => g.items).find((i) => path === i.href || path.startsWith(i.href + "/"));
  if (item?.perm && !can(item.perm))
    return (
      <Shell>
        <Empty icon={<Lock size={20} />} title={t("Раздел недоступен для вашей роли")} text={t("Права доступа определяются ролью пользователя и проверяются на сервере.")} />
      </Shell>
    );
  return <Shell>{children}</Shell>;
}
