"use client";
import Link from "next/link";
import {useEffect, useState} from "react";
import type {PhotoModel} from "@auvylen/contracts";
import {AccountError} from "@/lib/account-api";
import {modelState, photoCheckRequest, photoModelCopy, photoModelsSchema} from "@/lib/photo-check-api";
import {useI18n} from "./i18n/provider";
import {LoadFailed, SignInPrompt} from "./sign-in-prompt";

/** One clearly labelled entrance per model, each with its own availability. */
export function PhotoModels() {
  const {t} = useI18n();
  const [models, setModels] = useState<PhotoModel[] | null>(null);
  const [signedOut, setSignedOut] = useState(false);
  const [error, setError] = useState("");
  const [version, setVersion] = useState(0);
  useEffect(() => {
    let active = true;
    photoCheckRequest("/models", photoModelsSchema).then(value => {if (active) setModels(value);}).catch(failure => {
      if (!active) return;
      if (failure instanceof AccountError && failure.status === 401) setSignedOut(true);
      else setError(failure instanceof Error ? failure.message : "Service temporarily unavailable.");
    });
    return () => {active = false;};
  }, [version]);
  return <section className="max-w-3xl">
    <p className="eyebrow">{t("Photo check")}</p>
    <h1 className="text-3xl font-medium">{t("Choose a photo check")}</h1>
    <p className="mt-4 leading-7 text-[#63706a]">{t("Two separate models. Each has its own terms and its own result.")}</p>
    {signedOut && <SignInPrompt next="/photo-check"/>}
    {error && <LoadFailed message={error} retry={() => {setError(""); setVersion(value => value + 1);}}/>}
    {!signedOut && !error && !models && <p className="mt-6">{t("Loading…")}</p>}
    <ul className="mt-8 grid gap-4 sm:grid-cols-2">{Object.entries(photoModelCopy).map(([slug, copy]) => {
      const model = models?.find(item => item.slug === slug);
      return <li key={slug} className="flex flex-col rounded-lg border border-black/10 bg-white/70 p-5" aria-labelledby={`model-${slug}`}>
        <p className="text-sm text-[#63706a]">{t(copy.maker)}</p>
        <h2 id={`model-${slug}`} className="mt-1 text-xl">{t(copy.name)}</h2>
        <p className="mt-3 grow leading-7">{t(copy.summary)}</p>
        {model && <p className="mt-4 text-sm font-medium">{t(modelState(model.reason))}</p>}
        {model && <Link className={`${model.available ? "button-primary" : "button-secondary"} mt-4 self-start`} href={`/photo-check/${slug}`}>{t(model.available ? "Use {name}" : "About {name}", {name: t(copy.name)})}</Link>}
      </li>;
    })}</ul>
  </section>;
}
