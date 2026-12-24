"use client";
import Link from "next/link";
import {useCallback, useEffect, useRef, useState} from "react";
import {z} from "zod";
import type {NativeCheckResult, PhotoModel} from "@auvylen/contracts";
import {AccountError} from "@/lib/account-api";
import {nativeConsentVersion, nativeRefusals, nativeResultSchema, photoCheckRequest, photoModelCopy, photoModelsSchema, shrinkPhoto} from "@/lib/photo-check-api";
import {useI18n} from "./i18n/provider";

const box = "rounded-lg border border-black/10 bg-white/70 p-5";
type Selected = {file: File; url: string};
const message = (failure: unknown) => failure instanceof Error ? failure.message : "Service temporarily unavailable.";

/** A standalone Auvylen model. Never sends a photo to the Gemini check. */
export function NativeCheck({slug}: {slug: string}) {
  const {t} = useI18n();
  const copy = photoModelCopy[slug];
  const name = t(copy.name);
  const [model, setModel] = useState<PhotoModel | null>(null);
  const [signedOut, setSignedOut] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [adult, setAdult] = useState(false);
  const [agreed, setAgreed] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [selected, setSelected] = useState<Selected[]>([]);
  const [result, setResult] = useState<NativeCheckResult | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const [version, setVersion] = useState(0);
  const load = useCallback(() => setVersion(value => value + 1), []);
  useEffect(() => {
    let active = true;
    photoCheckRequest("/models", photoModelsSchema).then(list => {
      if (!active) return;
      const found = list.find(item => item.slug === slug && item.kind === "native");
      if (found) setModel(found); else setError("Service temporarily unavailable.");
    }).catch(failure => {
      if (!active) return;
      if (failure instanceof AccountError && failure.status === 401) setSignedOut(true); else setError(message(failure));
    });
    return () => {active = false;};
  }, [slug, version]);
  useEffect(() => () => selected.forEach(item => URL.revokeObjectURL(item.url)), [selected]);
  useEffect(() => {if (result) heading.current?.focus();}, [result]);

  const run = async (action: () => Promise<void>) => {
    setBusy(true); setError("");
    try {await action();} catch (failure) {setError(message(failure)); load();} finally {setBusy(false);}
  };
  const choose = (files: FileList | null) => {
    setError(""); setConfirmed(false);
    const list = Array.from(files ?? []).filter(file => ["image/jpeg", "image/png"].includes(file.type));
    if (list.length > 5) setError("You can check up to 5 photos at a time.");
    setSelected(list.slice(0, 5).map(file => ({file, url: URL.createObjectURL(file)})));
  };
  const check = () => run(async () => {
    const photos = await Promise.all(selected.map(item => shrinkPhoto(item.file).catch(() => {
      throw new Error("One of these photos could not be opened. Use JPEG or PNG photos.");
    })));
    setResult(await photoCheckRequest(`/models/${slug}/analyses`, nativeResultSchema, {photos, self_and_adult_confirmed: confirmed}));
    setConfirmed(false); // Confirmed again for every upload.
  });

  return <section className="max-w-3xl">
    <p className="mb-4 text-sm"><Link className="underline" href="/photo-check">{t("All photo checks")}</Link></p>
    <p className="eyebrow">{t("Photo check")} · {t(copy.maker)}</p>
    <h1 className="text-3xl font-medium">{name}</h1>
    <p className="mt-4 leading-7 text-[#63706a]">{t(copy.summary)}</p>
    {signedOut && <><p className="mt-6">{t("Sign in to check your photos.")}</p>
      <p className="mt-4 flex gap-5"><Link className="button-primary" href="/login">{t("Sign in")}</Link><Link className="underline" href="/register">{t("Create account")}</Link></p></>}
    {!signedOut && !model && !error && <p className="mt-6">{t("Loading…")}</p>}
    {model && !model.available && <div role="status" className={`mt-6 ${box}`}>
      <p>{t(model.reason === "safeguards_pending" ? "{name} isn't open yet. We're finishing its own safety checks first." : "{name} is not available right now.", {name})}</p>
      <Link className="button-secondary mt-4 inline-flex" href="/photo-check/gemini">{t("Use {name}", {name: t(photoModelCopy.gemini.name)})}</Link>
    </div>}
    {model?.available && model.consent_required && <div className={`mt-6 ${box}`}>
      <h2 className="text-xl">{t("Before you start")}</h2>
      <p className="mt-3 leading-7">{t("Auvylen checks your photos on its own server and gives each one a score. Photos and scores are not saved, and nothing is sent to Google.")}</p>
      <p className="mt-3 leading-7">{t("Only upload photos of yourself. You must be 18 or older.")}</p>
      <label className="mt-4 flex items-start gap-3"><input className="mt-1.5" type="checkbox" checked={adult} onChange={event => setAdult(event.target.checked)}/>{t("I am 18 or older.")}</label>
      <label className="mt-2 flex items-start gap-3"><input className="mt-1.5" type="checkbox" checked={agreed} onChange={event => setAgreed(event.target.checked)}/>{t("I agree that Auvylen analyses my appearance in these photos to give a score.")}</label>
      <button className="button-primary mt-5" disabled={!adult || !agreed || busy} onClick={() => void run(async () => {
        await photoCheckRequest(`/models/${slug}/consent`, z.object({accepted: z.boolean()}), {consent_version: nativeConsentVersion, adult_confirmed: true, processing_accepted: true});
        load();
      })}>{t("Accept and continue")}</button>
    </div>}
    {model?.available && !model.consent_required && !result && <div className={`mt-6 ${box}`}>
      <p>{t("Choose 1 to 5 photos of yourself (JPEG or PNG)")}</p>
      <label className="button-secondary mt-3 inline-flex cursor-pointer">{t(selected.length ? "Choose different photos" : "Choose photos")}
        <input className="sr-only" type="file" disabled={busy} accept="image/jpeg,image/png" multiple aria-label={t("Choose 1 to 5 photos of yourself (JPEG or PNG)")} onChange={event => choose(event.target.files)}/></label>
      {selected.length > 0 && <ul className="mt-4 grid grid-cols-3 gap-3 sm:grid-cols-5">{selected.map(item => <li key={item.url}>
        {/* eslint-disable-next-line @next/next/no-img-element -- local preview only */}
        <img src={item.url} alt="" className="aspect-[4/5] w-full rounded object-cover"/></li>)}</ul>}
      <label className="mt-5 flex items-start gap-3"><input className="mt-1.5" type="checkbox" disabled={busy} checked={confirmed} onChange={event => setConfirmed(event.target.checked)}/>{t("This is me and I'm 18+.")}</label>
      <button className="button-primary mt-5" disabled={!selected.length || !confirmed || busy} onClick={() => void check()}>{t(busy ? "Checking your photos…" : "Check my photos")}</button>
    </div>}
    {error && <p role="alert" className="mt-5 text-[#8c513c]">{t(error)}</p>}
    {result && <div className="mt-6 space-y-4">
      <h2 ref={heading} tabIndex={-1} className="text-2xl outline-none">{t("Your results")}</h2>
      {result.photos.map(photo => <article key={photo.index} className={`${box} flex gap-4`}>
        {/* eslint-disable-next-line @next/next/no-img-element -- local preview only */}
        {selected[photo.index] && <img src={selected[photo.index].url} alt="" className="aspect-[4/5] w-28 shrink-0 rounded object-cover"/>}
        {photo.score !== null
          ? <p className="text-3xl tabular-nums">{photo.score.toFixed(1)} <span className="text-base text-[#63706a]">/ {result.scale[1]}</span></p>
          : <p>{t(nativeRefusals[photo.refusal_reason ?? "cannot_analyse"])}</p>}
      </article>)}
      <p className="text-sm leading-6 text-[#63706a]">{t("This is a subjective estimate, not an objective rating or a measure of your worth.")} {t("Model version")}: <code className="break-all">{result.version}</code></p>
      <button className="button-secondary" onClick={() => {setResult(null); setSelected([]);}}>{t("Check other photos")}</button>
    </div>}
  </section>;
}
