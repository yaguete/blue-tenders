"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { LoadingState } from "@/components/loading-state";
import { api } from "@/lib/api";
import { t } from "@/lib/i18n";

type SectionRow = { id?: string; title?: string; name?: string; fit?: { line: string } };
type Updates = {
  count: number;
  email_alerts: boolean;
  sections: Record<string, SectionRow[]>;
};

const ORDER = [
  ["changes", "Changes in your saved calls"],
  ["closing", "Closing soon"],
  ["new", "New calls that fit your profile"],
  ["coming", "Coming up"],
  ["consortia", "Consortia wrapping up"],
  ["network", "Your network"],
  ["editions", "Possible next editions"],
] as const;

export default function UpdatesPage() {
  const [body, setBody] = useState<Updates | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Updates>("/me/updates")
      .then((next) => {
        setBody(next);
        api("/me/updates/seen", { method: "POST" }).catch(() => undefined);
      })
      .catch((err: Error) => setError(err.message));
  }, []);

  if (error) return <p className="text-sm">{t("signIn")}</p>;
  if (!body) return <LoadingState label={t("loading")} />;
  const empty = ORDER.every(([key]) => (body.sections[key] || []).length === 0);

  return (
    <div className="max-w-xl space-y-6 text-sm">
      <h1 className="text-3xl font-semibold tracking-tight">{t("updatesTitle")}</h1>
      {!body.email_alerts && <p className="text-muted-foreground">{t("emailOff")}</p>}
      {body.email_alerts && (
          <button
            type="button"
            className="underline"
            onClick={async () => {
              const alerts = await api<{ items: { id: string; kind: string }[] }>("/alerts");
              const digest = alerts.items.find((row) => row.kind === "digest");
              if (digest) {
                await api(`/alerts/${digest.id}`, {
                  method: "PATCH",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify({ consent: true }),
                });
                return;
              }
              await api("/alerts", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ kind: "digest", cadence: "weekly", consent: true, filters: {} }),
              });
            }}
          >
          {t("turnOnEmail")}
        </button>
      )}
      {empty && <p>{t("updatesEmpty")}</p>}
      {ORDER.map(([key, title]) => {
        const rows = body.sections[key] || [];
        if (rows.length === 0) return null;
        return (
          <section key={key}>
            <h2 className="text-lg font-semibold">{title}</h2>
            <ul className="mt-2 space-y-2">
              {rows.map((row) => (
                <li key={row.id || row.title || row.name}>
                  {row.id ? <Link className="underline" href={`/opportunities/${row.id}`}>{row.title || row.name}</Link> : row.title || row.name}
                  {row.fit?.line && <p className="text-muted-foreground">{row.fit.line}</p>}
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </div>
  );
}
