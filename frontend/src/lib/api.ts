export const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

export type Card = {
  id: string;
  title: string;
  title_en: string | null;
  summary_en: string | null;
  kind: string | null;
  notice?: string | null;
  status: string | null;
  programme_id: string | null;
  country: string | null;
  deadline_at: string | null;
  deadline_day?: string | null;
  deadline_has_time?: boolean | null;
  opens_at?: string | null;
  published_at?: string | null;
  budget_total_eur: number | null;
  budget_amount?: number | null;
  budget_currency?: string | null;
  amount_max_eur: number | null;
  cofunding_min: number | null;
  cofunding_max: number | null;
  subsectors: string[];
  url: string;
  language: string | null;
  wrapping_up?: number | null;
  why?: string | null;
  fit?: { level: string; line: string };
};

export type Stats = {
  open: number;
  closing_soon: number;
  upcoming: number;
  undated?: number;
  closed: number;
  sources: number;
  checked_at: string | null;
  open_budget_eur: number;
  wrapping_up: number;
};

export type SearchResponse = {
  total: number;
  counts?: { all: number; kind: Record<string, number>; deadline?: Record<string, number> };
  unknown: Record<string, number>;
  suggestion: string | null;
  hidden_ineligible: number;
  facets?: {
    country?: { value: string; count: number }[];
    country_missing?: number;
  };
  items: Card[];
};

let accessToken: string | null = null;

export function setAccessToken(token: string | null) {
  accessToken = token;
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  if (typeof window !== "undefined") {
    if (!accessToken) {
      const { supabase } = await import("@/lib/session");
      const client = supabase();
      if (client) {
        const { data } = await client.auth.getSession();
        accessToken = data.session?.access_token ?? null;
      }
    }
    if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
    else if (process.env.NEXT_PUBLIC_DEMO_AUTH === "1") {
      const demo = window.localStorage.getItem("demo-user");
      if (demo) headers.set("X-Demo-User", demo);
    }
  }
  const response = await fetch(`${API_URL}${path}`, { ...init, headers, cache: "no-store" });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(detail || `Request failed (${response.status})`);
  }
  const type = response.headers.get("content-type") || "";
  if (type.includes("application/json")) return response.json() as Promise<T>;
  return response.text() as Promise<T>;
}
