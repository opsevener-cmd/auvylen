"use client";
import {useState} from "react";
import type {CollectionStudy} from "@auvylen/contracts";
import {useI18n} from "./i18n/provider";
import {accountRequest} from "@/lib/account-api";
import {studiesPath as base, studySavedSchema} from "@/lib/studies-api";
import {studyConsentEn, studyConsentZh} from "@/lib/study-consent";
import {holdoutConsentEn, holdoutConsentZh} from "@/lib/study-consent-holdout";

/** Keyed by study, so text edited for one study is never published to another. */
export function ConsentForm({study, run}: {study: CollectionStudy; run: (action: () => Promise<unknown>) => Promise<void>}) {
  const {t} = useI18n();
  const holdout = study.partition === "holdout";
  const [textEn, setTextEn] = useState(holdout ? holdoutConsentEn : studyConsentEn);
  const [textZh, setTextZh] = useState(holdout ? holdoutConsentZh : studyConsentZh);
  const [contactEn, setContactEn] = useState("");
  const [contactZh, setContactZh] = useState("");
  const [rights, setRights] = useState("");
  return <details className="mt-6"><summary>{t("Publish a new consent version")}</summary>
    <p className="mt-3 text-sm">{t("The sample is a starting point, not legal approval. State purpose, processors and locations, permissions for portraits, annotations and research weights, risks, removal contact, retention and limits of deleting derived models. New versions pause collection and require fresh consent for new work.")}</p>
    {holdout && <p className="mt-3 text-sm">{t("This sample covers testing only. It does not allow training on holdout portraits or ratings.")}</p>}
    {holdout && study.photo_count > 0 && <p className="mt-3 font-semibold">{t("Portraits already exist. If you publish a new version, none of them, nor their ratings, will count any more. Each contributor must accept it, delete the old portrait and upload again.")}</p>}
    <form className="study-form mt-4" onSubmit={e => {e.preventDefault(); void run(() => accountRequest(`${base}/${study.id}/consent`, studySavedSchema, {idempotency_key: crypto.randomUUID(), text_en: textEn, text_zh: textZh, contact_en: contactEn, contact_zh: contactZh, rights_reference: rights}));}}>
      <label>{t("Consent text · English")}<textarea rows={8} value={textEn} onChange={e => setTextEn(e.target.value)} minLength={100} maxLength={12000} required /></label>
      <label>{t("Consent text · 简体中文")}<textarea rows={8} value={textZh} onChange={e => setTextZh(e.target.value)} minLength={50} maxLength={12000} required /></label>
      <label>{t("Removal contact and operator · English")}<input value={contactEn} onChange={e => setContactEn(e.target.value)} minLength={3} maxLength={300} required /></label>
      <label>{t("Removal contact and operator · 简体中文")}<input value={contactZh} onChange={e => setContactZh(e.target.value)} minLength={3} maxLength={300} required /></label>
      <label>{t("Rights review reference")}<input value={rights} onChange={e => setRights(e.target.value)} minLength={3} maxLength={200} required /></label>
      <button className="button-primary">{t("Publish immutable consent version")}</button>
    </form></details>;
}
