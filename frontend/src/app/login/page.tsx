"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { supabase } from "@/lib/session";
import { t } from "@/lib/i18n";

const emailLogin = process.env.NEXT_PUBLIC_EMAIL_LOGIN === "1";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const sb = supabase();

  async function google() {
    if (!sb) return;
    const current = await sb.auth.getSession();
    const next = window.location.origin + "/welcome";
    if (current.data.session?.user.is_anonymous) {
      const linked = await sb.auth.linkIdentity({ provider: "google", options: { redirectTo: next } });
      if (!linked.error) return;
      window.sessionStorage.setItem("anonymous-token", current.data.session.access_token);
    }
    await sb.auth.signInWithOAuth({ provider: "google", options: { redirectTo: next } });
  }

  async function send(event: React.FormEvent) {
    event.preventDefault();
    if (!sb) return;
    setError(null);
    const { error: otpError } = await sb.auth.signInWithOtp({ email, options: { emailRedirectTo: window.location.origin + "/welcome" } });
    if (otpError) setError(otpError.message);
    else setSent(true);
  }

  async function verify(event: React.FormEvent) {
    event.preventDefault();
    if (!sb) return;
    const { error: verifyError } = await sb.auth.verifyOtp({ email, token: code, type: "email" });
    if (verifyError) setError(verifyError.message);
    else router.push("/welcome");
  }

  if (!sb) return <p className="text-sm">{t("loginMissing")}</p>;

  return (
    <div className="max-w-md space-y-4 text-sm">
      <h1 className="text-3xl font-semibold tracking-tight">{t("signInLink")}</h1>
      <button type="button" className="bg-primary px-3 py-2 text-primary-foreground" onClick={google}>
        {t("continueGoogle")}
      </button>
      {emailLogin && (
        <form className="space-y-3" onSubmit={sent ? verify : send}>
          <p className="text-muted-foreground">{t("checkEmail")}</p>
          <input
            type="email"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="you@organisation.org"
            className="w-full border border-border px-2 py-1"
          />
          {sent && (
            <input
              inputMode="numeric"
              autoComplete="one-time-code"
              required
              value={code}
              onChange={(event) => setCode(event.target.value)}
              placeholder={t("codeLabel")}
              className="w-full border border-border px-2 py-1"
            />
          )}
          <button type="submit" className="bg-primary px-3 py-2 text-primary-foreground">
            {sent ? t("signInLink") : t("sendCode")}
          </button>
        </form>
      )}
      {error && <p className="text-status-urgent">{error}</p>}
    </div>
  );
}
