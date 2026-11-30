import { currentLang, t } from "@/i18n";
/**
 * API client. The access token lives only in memory; the refresh token is an httpOnly
 * cookie scoped to /api/auth, so it is never readable by scripts. On 401 the client
 * transparently refreshes once and retries.
 */
let accessToken: string | null = null;
let refreshing: Promise<boolean> | null = null;
let onUnauthorized: (() => void) | null = null;

export class ApiError extends Error {
  status: number;
  fields?: { field: string; message: string }[];
  constructor(status: number, message: string, fields?: { field: string; message: string }[]) {
    super(message);
    this.status = status;
    this.fields = fields;
  }
}

export function setAccessToken(t: string | null) {
  accessToken = t;
}
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn;
}

export async function refreshSession(): Promise<boolean> {
  if (!refreshing) {
    refreshing = (async () => {
      try {
        const r = await fetch("/api/auth/refresh", { method: "POST", credentials: "same-origin" });
        if (!r.ok) return false;
        const d = await r.json();
        accessToken = d.access_token;
        return true;
      } catch {
        return false;
      } finally {
        setTimeout(() => (refreshing = null), 0);
      }
    })();
  }
  return refreshing;
}

type Query = Record<string, string | number | boolean | null | undefined>;

export function qs(q?: Query): string {
  if (!q) return "";
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}

async function parseError(r: Response): Promise<ApiError> {
  let msg = t("Ошибка {status}", { status: r.status });
  let fields;
  try {
    const d = await r.json();
    msg = d?.error?.message && d?.detail ? (d.error.fields ? d.detail : d.error.message) : d?.detail || msg;
    fields = d?.error?.fields;
  } catch {
    /* non-JSON */
  }
  return new ApiError(r.status, typeof msg === "string" ? msg : JSON.stringify(msg), fields);
}

export async function request(path: string, init: RequestInit = {}, retry = true): Promise<Response> {
  const headers = new Headers(init.headers);
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  // the backend translates server-generated texts (errors, labels, assistant answers) for the Kazakh UI
  headers.set("Accept-Language", currentLang());
  const r = await fetch(path, { ...init, headers, credentials: "same-origin" });
  if (r.status === 401 && retry && !path.startsWith("/api/auth/")) {
    if (await refreshSession()) return request(path, init, false);
    onUnauthorized?.();
  }
  if (!r.ok) throw await parseError(r);
  return r;
}

export async function api<T = unknown>(path: string, opts: { method?: string; body?: unknown; query?: Query; form?: FormData } = {}): Promise<T> {
  const init: RequestInit = { method: opts.method || (opts.body || opts.form ? "POST" : "GET") };
  if (opts.form) init.body = opts.form;
  else if (opts.body !== undefined) {
    init.body = JSON.stringify(opts.body);
    init.headers = { "Content-Type": "application/json" };
  }
  const r = await request(path + qs(opts.query), init);
  if (r.status === 204) return undefined as T;
  return r.json() as Promise<T>;
}

/** Download a protected file (PDF/XLSX) using the in-memory token. */
export async function download(path: string, filename: string, query?: Query) {
  const r = await request(path + qs(query));
  const blob = await r.blob();
  const cd = r.headers.get("Content-Disposition");
  const m = cd && /filename="?([^"]+)"?/.exec(cd);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = m?.[1] || filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

/** Fetch a protected image as an object URL. */
export async function blobUrl(path: string): Promise<string> {
  const r = await request(path);
  return URL.createObjectURL(await r.blob());
}
