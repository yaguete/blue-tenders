"use client";

import { useEffect, useState } from "react";
import { LoadingState } from "@/components/loading-state";
import { api } from "@/lib/api";
import { t } from "@/lib/i18n";

type Alert = {
  id: string;
  kind: string;
  name: string | null;
  cadence: string;
  paused: boolean;
  empty_digest: boolean;
  consent_at: string | null;
  filters: { subsector?: string[] };
};

export default function AlertsPage() {
  const [rows, setRows] = useState<Alert[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  function load() {
    api<{ items: Alert[] }>("/alerts")
      .then((body) => setRows(body.items))
      .catch((err: Error) => setError(err.message));
  }

  useEffect(load, []);

  if (error) return <p className="text-sm">{t("signIn")}</p>;
  if (!rows) return <LoadingState label={t("loading")} />;
  if (rows.length === 0) return <p className="text-sm">{t("alertsEmpty")}</p>;

  return (
    <div className="max-w-xl space-y-4 text-sm">
      <h1 className="text-3xl font-semibold tracking-tight">{t("alertsTitle")}</h1>
      <ul className="space-y-3">
        {rows.map((row) => (
          <li key={row.id} className="border border-border p-3">
            <p className="font-medium">{row.name || row.kind}</p>
            <p className="text-muted-foreground">{(row.filters.subsector || []).join(", ") || "All calls"}</p>
            <div className="mt-2 flex flex-wrap gap-3">
              <select
                value={row.cadence}
                onChange={(event) => api(`/alerts/${row.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ cadence: event.target.value }) }).then(load)}
                className="border border-border px-2 py-1"
              >
                <option value="weekly">weekly</option>
                <option value="daily">daily</option>
              </select>
              <label className="inline-flex items-center gap-1">
                <input type="checkbox" checked={row.paused} onChange={(event) => api(`/alerts/${row.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ paused: event.target.checked }) }).then(load)} />
                paused
              </label>
              <label className="inline-flex items-center gap-1">
                <input type="checkbox" checked={row.empty_digest} onChange={(event) => api(`/alerts/${row.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ empty_digest: event.target.checked }) }).then(load)} />
                quiet week line
              </label>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
