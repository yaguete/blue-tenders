"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { t } from "@/lib/i18n";

type Subsector = { id: string; name: string };

export default function ProfilePage() {
  const [name, setName] = useState("");
  const [country, setCountry] = useState("");
  const [entity, setEntity] = useState("foundation");
  const [subs, setSubs] = useState<Subsector[]>([]);
  const [picked, setPicked] = useState<string[]>([]);
  const [trl, setTrl] = useState("");
  const [description, setDescription] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<{ subsectors: Subsector[] }>("/vertical").then((body) => setSubs(body.subsectors)).catch(() => setError(t("error")));
    api<{ profile: { name?: string; country?: string | null; entity_type?: string | null; subsectors?: string[]; trl?: number | null; description?: string | null } | null }>("/me")
      .then((body) => {
        const profile = body.profile;
        if (!profile) return;
        setName(profile.name || "");
        setCountry(profile.country || "");
        setEntity(profile.entity_type || "foundation");
        setPicked(profile.subsectors || []);
        setTrl(profile.trl ? String(profile.trl) : "");
        setDescription(profile.description || "");
      })
      .catch(() => setError(t("signIn")));
  }, []);

  return (
    <form
      className="max-w-md space-y-3 text-sm"
      onSubmit={async (event) => {
        event.preventDefault();
        setMessage(null);
        try {
          await api("/me/profile", {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              name,
              country,
              entity_type: entity,
              subsectors: picked,
              trl: trl ? Number(trl) : null,
              description,
            }),
          });
          setMessage(t("profileSaved"));
        } catch {
          setMessage(t("profileError"));
        }
      }}
    >
      <h1 className="text-3xl font-semibold tracking-tight">Organisation</h1>
      {error && <p>{error}</p>}
      <label className="block">
        Name
        <input value={name} onChange={(event) => setName(event.target.value)} className="mt-1 w-full border border-border px-2 py-1" />
      </label>
      <label className="block">
        Country
        <input value={country} onChange={(event) => setCountry(event.target.value)} className="mt-1 w-full border border-border px-2 py-1" />
      </label>
      <label className="block">
        Entity type
        <select value={entity} onChange={(event) => setEntity(event.target.value)} className="mt-1 w-full border border-border px-2 py-1">
          <option value="foundation">foundation</option>
          <option value="sme">sme</option>
          <option value="large_company">large company</option>
          <option value="research">research</option>
          <option value="university">university</option>
          <option value="public_body">public body</option>
        </select>
      </label>
      <div className="flex flex-wrap gap-2">
        {subs.map((sub) => (
          <button
            key={sub.id}
            type="button"
            className={`border px-2 py-1 ${picked.includes(sub.id) ? "border-foreground" : "border-border"}`}
            onClick={() => setPicked((current) => current.includes(sub.id) ? current.filter((id) => id !== sub.id) : [...current, sub.id])}
          >
            {sub.name}
          </button>
        ))}
      </div>
      <label className="block">
        TRL
        <input value={trl} onChange={(event) => setTrl(event.target.value)} className="mt-1 w-full border border-border px-2 py-1" />
      </label>
      <label className="block">
        {t("descriptionLabel")}
        <textarea value={description} maxLength={500} onChange={(event) => setDescription(event.target.value)} className="mt-1 w-full border border-border px-2 py-1" rows={3} />
      </label>
      <button type="submit" className="bg-primary px-3 py-2 text-primary-foreground">Save</button>
      {message && <p>{message}</p>}
      <p className="flex gap-4 pt-2">
        <Link className="underline" href="/saved">{t("savedTitle")}</Link>
        <Link className="underline" href="/alerts">{t("alertsTitle")}</Link>
        <Link className="underline" href="/updates">{t("updatesTitle")}</Link>
      </p>
    </form>
  );
}
