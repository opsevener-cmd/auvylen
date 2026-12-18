"use client";

import {useEffect, useId, useRef, useState} from "react";
import {AccountError, accountRequest, sessionSchema} from "@/lib/account-api";
import {studyErrors} from "@/lib/studies-api";
import {useI18n} from "./i18n/provider";

/** Signed out, or an Owner action that needs a sign-in from the last few minutes. */
export function needsSignIn(error: unknown): boolean {
  return error instanceof AccountError && (error.status === 401 || error.message === studyErrors.study_fresh_signin);
}

/**
 * Sign in again without leaving the page, so the study, invitation and form input survive.
 * It scrolls itself into view: the action that needed it may be far down the page (on a phone
 * or tablet an off-screen prompt looks like the action silently stopped).
 */
export function SignInAgain({done}: {done: () => void}) {
  const {t} = useI18n();
  const heading = useId();
  const form = useRef<HTMLFormElement | null>(null);
  const secret = useRef<HTMLInputElement | null>(null);
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    // Prefill the username when the session still exists; a signed-out user just types it.
    accountRequest("/auth/me", sessionSchema).then(value => {if (active) setIdentifier(value.user.login_identifier);}, () => undefined);
    form.current?.scrollIntoView({block: "center"});
    secret.current?.focus({preventScroll: true});
    return () => {active = false;};
  }, []);
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      await accountRequest("/auth/login", sessionSchema, {login_identifier: identifier, password});
      setPassword(""); done();
    } catch (e) {setError(e instanceof Error ? e.message : "Service temporarily unavailable.");}
    finally {setBusy(false);}
  }
  return <form ref={form} className="study-panel study-form mt-6" onSubmit={submit} aria-labelledby={heading}>
    <h2 id={heading}>{t("Confirm it's you")}</h2>
    <p className="text-sm">{t("For safety, study changes need a sign-in from the last few minutes. Enter your password to continue where you left off.")}</p>
    <label>{t("Username or email-like identifier")}<input value={identifier} onChange={e => setIdentifier(e.target.value)} autoComplete="username" minLength={3} maxLength={120} required /></label>
    <label>{t("Password")}<input ref={secret} value={password} onChange={e => setPassword(e.target.value)} type="password" autoComplete="current-password" minLength={12} maxLength={128} required /></label>
    <button className="button-primary" disabled={busy}>{t("Confirm and continue")}</button>
    {error && <p role="alert">{t(error)}</p>}
  </form>;
}
