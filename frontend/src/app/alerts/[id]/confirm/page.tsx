"use client";

import { Suspense, useState } from "react";
import { useParams, useSearchParams } from "next/navigation";
import { API_URL } from "@/lib/api";
import { t } from "@/lib/i18n";

function ConfirmForm() {
  const params = useParams<{ id: string }>();
  const search = useSearchParams();
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const token = search.get("token") || "";

  async function confirm() {
    const response = await fetch(
      `${API_URL}/alerts/${params.id}/confirm?token=${encodeURIComponent(token)}`,
      { method: "POST" },
    );
    if (!response.ok) setError(t("error"));
    else setDone(true);
  }

  if (!token) return <p className="text-sm">{t("error")}</p>;
  if (done) return <p className="text-sm">This address will receive alerts.</p>;
  return (
    <div className="max-w-md space-y-3 text-sm">
      <h1 className="text-3xl font-semibold tracking-tight">Confirm this address</h1>
      <button type="button" className="bg-primary px-3 py-2 text-primary-foreground" onClick={confirm}>
        Confirm
      </button>
      {error && <p>{error}</p>}
    </div>
  );
}

export default function ConfirmPage() {
  return (
    <Suspense>
      <ConfirmForm />
    </Suspense>
  );
}
