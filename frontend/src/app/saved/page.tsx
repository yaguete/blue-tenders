"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { LoadingState } from "@/components/loading-state";
import { api, API_URL } from "@/lib/api";
import { t } from "@/lib/i18n";

type Row = {
  opportunity_id: string;
  title: string | null;
  deadline_at: string | null;
  source_id: string | null;
  status: string;
  note: string;
  missing: boolean;
  changes: { label: string; old: string; new: string }[];
  merged_into: { id: string; title: string } | null;
  may_be_open: { id: string; title: string }[];
};

const STATUSES = ["watching", "preparing", "submitted", "won", "lost", "dropped"];

export default function SavedPage() {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [calendar, setCalendar] = useState<string | null>(null);

  function load() {
    api<{ items: Row[] }>("/saved")
      .then((body) => setRows(body.items))
      .catch((err: Error) => setError(err.message));
  }

  useEffect(load, []);

  async function update(id: string, body: Record<string, unknown>) {
    await api(`/saved/${id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    load();
  }

  if (error) return <p className="text-sm">{t("signIn")}</p>;
  if (!rows) return <LoadingState label={t("loading")} />;
  if (rows.length === 0) return <p className="text-sm">{t("savedEmpty")}</p>;

  return (
    <div className="space-y-4">
      <div className="flex items-baseline justify-between">
        <h1 className="text-3xl font-semibold tracking-tight">{t("savedTitle")}</h1>
        <button
          type="button"
          className="text-sm underline"
          onClick={async () => {
            const me = await api<{ calendar_token: string }>("/me");
            setCalendar(`${API_URL}/calendar/${me.calendar_token}.ics`);
          }}
        >
          {t("subscribeCalendar")}
        </button>
      </div>
      {calendar && (
        <p className="text-sm">
          <a className="underline" href={calendar}>{calendar}</a>
        </p>
      )}
      <ul className="space-y-4">
        {rows.map((row) => (
          <li key={row.opportunity_id} className="border border-border p-3 text-sm">
            {row.missing ? (
              <p>{row.title || row.opportunity_id}. {t("missingCall")}</p>
            ) : (
              <Link className="font-medium underline" href={`/opportunities/${row.opportunity_id}`}>{row.title}</Link>
            )}
            <p className="mt-1 font-mono text-xs text-muted-foreground">
              {row.source_id || "—"} · {days(row.deadline_at)}
            </p>
            {row.changes.length > 0 && (
              <p className="mt-1">{t("changed")}: {row.changes.map((change) => `${change.label} ${String(change.old)} → ${String(change.new)}`).join("; ")}</p>
            )}
            {row.merged_into && (
              <p className="mt-1">{t("mergedInto")} <Link className="underline" href={`/opportunities/${row.merged_into.id}`}>{row.merged_into.title}</Link></p>
            )}
            {row.may_be_open.length > 0 && (
              <p className="mt-1">{t("mayBeOpen")} {row.may_be_open.map((item) => item.title).join(", ")}</p>
            )}
            <div className="mt-2 flex flex-wrap gap-3">
              <select value={row.status} onChange={(event) => update(row.opportunity_id, { status: event.target.value })} className="border border-border px-2 py-1">
                {STATUSES.map((status) => (
                  <option key={status} value={status}>{status}</option>
                ))}
              </select>
              <input
                defaultValue={row.note}
                placeholder={t("note")}
                className="border border-border px-2 py-1"
                onBlur={(event) => update(row.opportunity_id, { note: event.target.value })}
              />
              <button type="button" className="underline" onClick={() => api(`/saved/${row.opportunity_id}`, { method: "DELETE" }).then(load)}>
                {t("unsave")}
              </button>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

function days(iso: string | null): string {
  if (!iso) return "—";
  const left = Math.ceil((new Date(iso).getTime() - Date.now()) / 86400000);
  if (left < 0) return t("closedDays");
  if (left === 1) return t("daysLeftOne");
  return t("daysLeft").replace("{count}", String(left));
}
