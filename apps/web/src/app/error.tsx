"use client";
import Link from "next/link";
import {useEffect} from "react";
import {useI18n} from "@/components/i18n/provider";
import {logFailure} from "@/lib/logging";

/** Keeps the header and language, and never shows or logs the error's own text. */
export default function PageError({error, retry}: {error: Error & {digest?: string}; retry: () => void}) {
  const {t} = useI18n();
  useEffect(() => {logFailure("page_render_failed", error);}, [error]);
  return <section className="max-w-xl">
    <h1 className="text-3xl font-medium">{t("Something went wrong")}</h1>
    <p role="alert" className="mt-6">{t("This page couldn't be shown. Try again, or come back in a few minutes.")}</p>
    <p className="mt-6 flex flex-wrap items-center gap-5"><button type="button" className="button-primary" onClick={() => retry()}>{t("Try again")}</button><Link className="underline" href="/">{t("Home")}</Link></p>
  </section>;
}
