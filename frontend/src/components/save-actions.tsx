"use client";

import { Bookmark, EyeOff } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api } from "@/lib/api";
import { t } from "@/lib/i18n";
import { ensureSession, supabase } from "@/lib/session";

const secondary =
  "inline-flex cursor-pointer items-center gap-1.5 border border-border bg-card px-2.5 py-1.5 text-sm hover:bg-muted";

export function SaveButton({ id, initial = false }: { id: string; initial?: boolean }) {
  const router = useRouter();
  const [on, setOn] = useState(initial);
  const [error, setError] = useState<string | null>(null);

  async function toggle() {
    setError(null);
    const ok = await ensureSession();
    if (!ok) {
      router.push("/login");
      return;
    }
    try {
      if (on) await api(`/saved/${id}`, { method: "DELETE" });
      else await api(`/saved/${id}`, { method: "POST" });
      setOn(!on);
    } catch {
      setError(t("signIn"));
    }
  }

  return (
    <span className="inline-flex items-center gap-2">
      <button type="button" className={secondary} aria-pressed={on} onClick={toggle}>
        <Bookmark className={`size-3.5 shrink-0 ${on ? "fill-current" : ""}`} aria-hidden />
        {on ? t("saved") : t("save")}
      </button>
      {error && <span className="text-xs text-muted-foreground">{error}</span>}
    </span>
  );
}

const REASONS = [
  ["out_of_sector", "reasonOutOfSector"],
  ["not_eligible", "reasonNotEligible"],
  ["too_big", "reasonTooBig"],
  ["already_known", "reasonAlreadyKnown"],
] as const;

export function NotInterested({ id }: { id: string }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [done, setDone] = useState<string | null>(null);

  async function choose(reason: string) {
    const session = await supabase()?.auth.getSession();
    if (!session?.data.session || session.data.session.user.is_anonymous) {
      router.push("/login");
      return;
    }
    await api(`/opportunities/${id}/dismiss`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reason }),
    });
    setDone(reason);
    setOpen(false);
  }

  if (done) {
    return (
      <span className="inline-flex items-center gap-1.5 border border-border px-2.5 py-1.5 text-sm text-muted-foreground">
        <EyeOff className="size-3.5 shrink-0" aria-hidden />
        {t("notInterested")}
      </span>
    );
  }
  return (
    <span className="relative inline-block">
      <button type="button" className={secondary} aria-expanded={open} onClick={() => setOpen((value) => !value)}>
        <EyeOff className="size-3.5 shrink-0" aria-hidden />
        {t("notInterested")}
      </button>
      {open && (
        <span className="absolute right-0 z-10 mt-1 block w-44 border border-border bg-card p-1 text-left text-sm">
          {REASONS.map(([id, key]) => (
            <button key={id} type="button" className="block w-full cursor-pointer px-2 py-1 text-left hover:bg-muted" onClick={() => choose(id)}>
              {t(key)}
            </button>
          ))}
        </span>
      )}
    </span>
  );
}
