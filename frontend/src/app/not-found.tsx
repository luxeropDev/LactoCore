import Link from "next/link";

export default function NotFound() {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-3 text-center">
      <div className="tnum text-[56px] font-semibold tracking-tight text-ink-3">404</div>
      <div className="text-[15px] font-medium">Страница не найдена</div>
      <Link href="/dashboard" className="btn btn-secondary mt-2">
        На главную
      </Link>
    </div>
  );
}
