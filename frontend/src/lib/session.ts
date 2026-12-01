"use client";

import { createClient, type Session, type SupabaseClient } from "@supabase/supabase-js";
import { useEffect, useState } from "react";
import { api, setAccessToken } from "@/lib/api";

let client: SupabaseClient | null | undefined;

export function supabase(): SupabaseClient | null {
  if (client !== undefined) return client;
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  client = url && key ? createClient(url, key, { auth: { persistSession: true, detectSessionInUrl: true } }) : null;
  return client;
}

export type Account = {
  user_id: string;
  email: string;
  is_anonymous: boolean;
  onboarding_state: "missing" | "skipped" | "complete";
  email_alerts: boolean;
  profile: {
    name?: string;
    pic?: string | null;
    entity_type?: string | null;
    country?: string | null;
    subsectors?: string[];
    basins?: string[];
    size?: string | null;
    trl?: number | null;
    role?: string | null;
    description?: string | null;
    cordis_confirmed_at?: string | null;
  } | null;
};

export function profileQuery(profile: Account["profile"], ignore: boolean): string {
  if (!profile || ignore) return "";
  const params = new URLSearchParams();
  if (profile.country) params.set("profile_country", profile.country);
  if (profile.entity_type) params.set("profile_entity", profile.entity_type);
  if (profile.trl) params.set("profile_trl", String(profile.trl));
  for (const id of profile.subsectors || []) params.append("profile_subsector", id);
  return params.toString();
}

export function useAccount() {
  const [session, setSession] = useState<Session | null>(null);
  const [ready, setReady] = useState(false);
  const [me, setMe] = useState<Account | null>(null);

  useEffect(() => {
    const sb = supabase();
    if (!sb) {
      setReady(true);
      return;
    }
    let cancel = false;
    sb.auth.getSession().then(({ data }) => {
      if (cancel) return;
      setAccessToken(data.session?.access_token ?? null);
      setSession(data.session);
      setReady(true);
    });
    const { data } = sb.auth.onAuthStateChange((_event, next) => {
      setAccessToken(next?.access_token ?? null);
      setSession(next);
      setReady(true);
    });
    return () => {
      cancel = true;
      data.subscription.unsubscribe();
    };
  }, []);

  useEffect(() => {
    if (!ready) return;
    const demo = typeof window !== "undefined" && process.env.NEXT_PUBLIC_DEMO_AUTH === "1";
    if (!session && !demo) {
      setMe(null);
      return;
    }
    let cancel = false;
    api<Account>("/me")
      .then((body) => {
        if (!cancel) setMe(body);
      })
      .catch(() => {
        if (!cancel) setMe(null);
      });
    return () => {
      cancel = true;
    };
  }, [ready, session]);

  return {
    ready,
    session,
    me,
    configured: Boolean(supabase()),
    anonymous: Boolean(session?.user.is_anonymous),
    email: session?.user.email || me?.email || "",
  };
}

export async function ensureSession(): Promise<boolean> {
  const sb = supabase();
  if (!sb) return process.env.NEXT_PUBLIC_DEMO_AUTH === "1";
  const current = await sb.auth.getSession();
  if (current.data.session) {
    setAccessToken(current.data.session.access_token);
    return true;
  }
  const created = await sb.auth.signInAnonymously();
  if (created.data.session) {
    setAccessToken(created.data.session.access_token);
    window.sessionStorage.setItem("anonymous-token", created.data.session.access_token);
    return true;
  }
  return false;
}

export async function mergeAnonymous() {
  const token = window.sessionStorage.getItem("anonymous-token");
  if (!token) return;
  const sb = supabase();
  const current = await sb?.auth.getSession();
  if (!current?.data.session || current.data.session.user.is_anonymous) return;
  if (current.data.session.access_token === token) return;
  setAccessToken(current.data.session.access_token);
  await api("/me/merge", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ anonymous_token: token }),
  }).catch(() => undefined);
  window.sessionStorage.removeItem("anonymous-token");
}
