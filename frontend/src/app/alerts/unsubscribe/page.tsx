"use client";

import { useState } from "react";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { API_URL } from "@/lib/api";
import { t } from "@/lib/i18n";

function UnsubscribeForm() {
  const params = useSearchParams();
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const id = params.get("id") || "";
  const token = params.get("token") || "";

  async function confirm() {
    const response = await fetch(`${API_URL}/alerts/unsubscribe?id=${encodeURIComponent(id)}&token=${encodeURIComponent(token)}`, { method: "POST" });
    if (!response.ok) setError(t("error"));
    else setDone(true);
  }

  if (!id || !token) return <p className="text-sm">{t("error")}</p>;
  if (done) return <p className="text-sm">{t("unsubscribed")}</p>;
  return (
    <div className="max-w-md space-y-3 text-sm">
      <h1 className="text-3xl font-semibold tracking-tight">{t("unsubscribeButton")}</h1>
      <button type="button" className="bg-primary px-3 py-2 text-primary-foreground" onClick={confirm}>
        {t("unsubscribeButton")}
      </button>
      {error && <p>{error}</p>}
    </div>
  );
}

export default function UnsubscribePage() {
  return (
    <Suspense>
      <UnsubscribeForm />
    </Suspense>
  );
}
