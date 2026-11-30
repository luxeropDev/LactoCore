"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { invalidate } from "@/hooks/useApi";
import { api, setAccessToken, setUnauthorizedHandler } from "./api";
import { currentLang } from "@/i18n";
import type { User } from "./types";

type AuthState = {
  user: User | null;
  loading: boolean;
  login: (username: string, password: string) => Promise<void>;
  /** Demo mode only (DEMO_MODE=true on the server): sign in as the seeded demo account of a role, no password. */
  demoLogin: (role: string) => Promise<void>;
  logout: () => Promise<void>;
  can: (perm: string) => boolean;
};

const Ctx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setAccessToken(null);
      invalidate("");
      setUser(null);
    });
    (async () => {
      try {
        const r = await fetch("/api/auth/refresh", { method: "POST", credentials: "same-origin", headers: { "Accept-Language": currentLang() } });
        if (r.ok) {
          const d = await r.json();
          setAccessToken(d.access_token);
          setUser(d.user);
        }
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const login = useCallback(async (username: string, password: string) => {
    const d = await api<{ access_token: string; user: User }>("/api/auth/login", { body: { username, password } });
    // never show another user's cached responses (data visibility depends on the role)
    invalidate("");
    setAccessToken(d.access_token);
    setUser(d.user);
  }, []);

  const demoLogin = useCallback(async (role: string) => {
    const d = await api<{ access_token: string; user: User }>("/api/auth/demo-login", { body: { role } });
    invalidate("");
    setAccessToken(d.access_token);
    setUser(d.user);
  }, []);

  const logout = useCallback(async () => {
    try {
      await api("/api/auth/logout", { method: "POST" });
    } catch {
      /* ignore */
    }
    setAccessToken(null);
    invalidate("");
    setUser(null);
  }, []);

  const can = useCallback((perm: string) => !!user?.permissions.includes(perm), [user]);
  const value = useMemo(() => ({ user, loading, login, demoLogin, logout, can }), [user, loading, login, demoLogin, logout, can]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth() {
  const c = useContext(Ctx);
  if (!c) throw new Error("useAuth outside provider");
  return c;
}
