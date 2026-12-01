"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { t } from "@/lib/i18n";

type Subsector = { id: string; name: string };
type Candidate = {
  pic: string | null;
  name: string;
  country: string | null;
  entity_type: string;
  subsectors: { id: string; count: number }[];
  projects: { acronym: string | null; title: string | null; year: number | null; role: string | null }[];
};

const emailAlerts = process.env.NEXT_PUBLIC_EMAIL_ALERTS === "1";

export default function WelcomePage() {
  const router = useRouter();
  const [step, setStep] = useState(0);
  const [query, setQuery] = useState("");
  const [candidates, setCandidates] = useState<Candidate[] | null>(null);
  const [name, setName] = useState("");
  const [pic, setPic] = useState("");
  const [country, setCountry] = useState("");
  const [entity, setEntity] = useState("foundation");
  const [confirmed, setConfirmed] = useState(false);
  const [subs, setSubs] = useState<Subsector[]>([]);
  const [basins, setBasins] = useState<string[]>([]);
  const [pickedSubs, setPickedSubs] = useState<string[]>([]);
  const [pickedBasins, setPickedBasins] = useState<string[]>([]);
  const [trl, setTrl] = useState("");
  const [size, setSize] = useState("");
  const [role, setRole] = useState("");
  const [description, setDescription] = useState("");
  const [cadence, setCadence] = useState("weekly");
  const [preview, setPreview] = useState<{ title: string }[]>([]);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api<{ onboarding_state: string }>("/me")
      .then((me) => {
        if (me.onboarding_state === "complete" || me.onboarding_state === "skipped") router.replace("/search");
      })
      .catch(() => undefined);
  }, [router]);

  useEffect(() => {
    api<{ subsectors: Subsector[]; basins: string[] }>("/vertical")
      .then((body) => {
        setSubs(body.subsectors);
        setBasins(body.basins);
      })
      .catch(() => setError(t("error")));
  }, []);

  async function lookup(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      const body = await api<{ items: Candidate[] }>(`/org/lookup?q=${encodeURIComponent(query)}`);
      setCandidates(body.items);
      if (body.items.length === 0) setError(t("lookupEmpty"));
    } catch {
      setError(t("signIn"));
    }
  }

  function confirm(candidate: Candidate) {
    setName(candidate.name);
    setPic(candidate.pic || "");
    setCountry(candidate.country || "");
    if (candidate.entity_type) setEntity(candidate.entity_type);
    setPickedSubs(candidate.subsectors.map((row) => row.id));
    setConfirmed(true);
    setStep(1);
  }

  async function saveProfile() {
    setError(null);
    try {
      await api("/me/profile", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name,
          pic,
          country,
          entity_type: entity,
          subsectors: pickedSubs,
          basins: pickedBasins,
          trl: trl ? Number(trl) : null,
          size,
          role,
          description,
          confirm_cordis: confirmed,
        }),
      });
      const params = new URLSearchParams();
      for (const id of pickedSubs) params.append("subsector", id);
      params.append("deadline", "open");
      params.append("deadline", "closing_soon");
      const found = await api<{ items: { title: string; title_en: string | null }[] }>(`/opportunities?${params}&limit=3`);
      setPreview(found.items.map((item) => ({ title: item.title_en || item.title })));
      setStep(2);
    } catch {
      setError(t("profileError"));
    }
  }

  async function finish() {
    await api("/alerts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        kind: "digest",
        cadence,
        filters: { subsector: pickedSubs },
        consent: emailAlerts,
      }),
    });
    router.push("/search");
  }

  async function skip() {
    await api("/me/skip", { method: "POST" }).catch(() => undefined);
    router.push("/search");
  }

  return (
    <div className="max-w-xl space-y-4 text-sm">
      <div className="flex items-baseline justify-between">
        <h1 className="text-3xl font-semibold tracking-tight">{[t("welcomeOrg"), t("welcomeWork"), t("welcomeAlerts")][step]}</h1>
        <button type="button" className="cursor-pointer underline" onClick={skip}>
          {t("welcomeSkip")}
        </button>
      </div>
      {step === 0 && (
        <form className="space-y-3" onSubmit={lookup}>
          <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder={t("lookupPlaceholder")} className="w-full border border-border px-2 py-1" />
          <button type="submit" className="bg-primary px-3 py-2 text-primary-foreground">{t("next")}</button>
          {candidates?.map((candidate) => (
            <div key={candidate.pic || candidate.name} className="border border-border p-3">
              <p className="font-medium">{candidate.name}</p>
              <p className="text-muted-foreground">{candidate.country} · {candidate.entity_type || "—"}</p>
              {candidate.projects.length > 0 && (
                <>
                  <p className="mt-2">{t("areYou")}</p>
                  <ul className="mt-1 list-disc pl-4">
                    {candidate.projects.map((project) => (
                      <li key={project.acronym || project.title}>{project.acronym || project.title}{project.year ? ` · ${project.year}` : ""}</li>
                    ))}
                  </ul>
                </>
              )}
              <button type="button" className="mt-2 underline" onClick={() => confirm(candidate)}>{t("confirmOrg")}</button>
            </div>
          ))}
          <label className="block">
            Name
            <input value={name} onChange={(event) => setName(event.target.value)} className="mt-1 w-full border border-border px-2 py-1" />
          </label>
          <button type="button" className="underline" onClick={() => setStep(1)}>{t("next")}</button>
        </form>
      )}
      {step === 1 && (
        <div className="space-y-3">
          <div className="flex flex-wrap gap-2">
            {subs.map((sub) => (
              <button
                key={sub.id}
                type="button"
                className={`border px-2 py-1 ${pickedSubs.includes(sub.id) ? "border-foreground" : "border-border"}`}
                onClick={() => setPickedSubs((current) => current.includes(sub.id) ? current.filter((id) => id !== sub.id) : [...current, sub.id])}
              >
                {sub.name}
              </button>
            ))}
          </div>
          <label className="block">
            Country
            <input value={country} onChange={(event) => setCountry(event.target.value)} className="mt-1 w-full border border-border px-2 py-1" />
          </label>
          <div className="flex flex-wrap gap-2">
            {basins.map((basin) => (
              <button
                key={basin}
                type="button"
                className={`border px-2 py-1 ${pickedBasins.includes(basin) ? "border-foreground" : "border-border"}`}
                onClick={() => setPickedBasins((current) => current.includes(basin) ? current.filter((id) => id !== basin) : [...current, basin])}
              >
                {basin.replaceAll("_", " ")}
              </button>
            ))}
          </div>
          <label className="block">
            TRL
            <input value={trl} onChange={(event) => setTrl(event.target.value)} className="mt-1 w-full border border-border px-2 py-1" />
          </label>
          <label className="block">
            Size
            <select value={size} onChange={(event) => setSize(event.target.value)} className="mt-1 w-full border border-border px-2 py-1">
              <option value="">—</option>
              <option value="micro">micro</option>
              <option value="small">small</option>
              <option value="medium">medium</option>
              <option value="large">large</option>
            </select>
          </label>
          <label className="block">
            Role
            <select value={role} onChange={(event) => setRole(event.target.value)} className="mt-1 w-full border border-border px-2 py-1">
              <option value="">—</option>
              <option value="coordinator">coordinator</option>
              <option value="partner">partner</option>
            </select>
          </label>
          <label className="block">
            {t("descriptionLabel")}
            <textarea value={description} maxLength={500} onChange={(event) => setDescription(event.target.value)} className="mt-1 w-full border border-border px-2 py-1" rows={3} />
          </label>
          <button type="button" className="bg-primary px-3 py-2 text-primary-foreground" onClick={saveProfile}>{t("next")}</button>
        </div>
      )}
      {step === 2 && (
        <div className="space-y-3">
          <p className="text-muted-foreground">{emailAlerts ? t("consentNote") : t("alertsNotOn")}</p>
          <ul className="list-disc pl-4">
            {preview.map((item) => (
              <li key={item.title}>{item.title}</li>
            ))}
          </ul>
          <label className="block">
            Cadence
            <select value={cadence} onChange={(event) => setCadence(event.target.value)} className="mt-1 w-full border border-border px-2 py-1">
              <option value="weekly">weekly</option>
              <option value="daily">daily</option>
            </select>
          </label>
          <button type="button" className="bg-primary px-3 py-2 text-primary-foreground" onClick={finish}>{t("createAlert")}</button>
        </div>
      )}
      {error && <p>{error}</p>}
    </div>
  );
}
