"use client";
import Link from "next/link";
import {authHref} from "@/lib/safe-next";
import {useI18n} from "./i18n/provider";

/** Shown instead of a photo check to a signed-out visitor. Both links lead back to `next`. */
export function SignInPrompt({next}: {next: string}) {
  const {t} = useI18n();
  return <>
    <p className="mt-6">{t("Sign in to check your photos.")}</p>
    <p className="mt-5 flex flex-wrap items-center gap-5"><Link className="button-primary" href={authHref("login", next)}>{t("Sign in")}</Link><Link className="underline" href={authHref("register", next)}>{t("Create account")}</Link></p>
  </>;
}

/** A page that could not load its data. Trying again beats asking the user to reload. */
export function LoadFailed({message, retry}: {message: string; retry: () => void}) {
  const {t} = useI18n();
  return <div className="mt-6"><p role="alert">{t(message)}</p>
    <button type="button" className="button-secondary mt-4" onClick={retry}>{t("Try again")}</button></div>;
}
