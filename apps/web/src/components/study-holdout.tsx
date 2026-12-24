"use client";
import type {CollectionStudy} from "@auvylen/contracts";
import {useState} from "react";
import {useI18n} from "./i18n/provider";
import {accountRequest} from "@/lib/account-api";
import {studiesPath as base, studySavedSchema} from "@/lib/studies-api";
import {canApproveEvaluation, canRenewEvaluation, canRegisterPlan, custodianNext, evaluationStatus} from "@/lib/study-holdout";

export function CustodianSteps({study}: {study: CollectionStudy}) {
  const {t} = useI18n();
  return <section className="study-panel" aria-labelledby="custodian-steps-heading">
    <h2 id="custodian-steps-heading">{t("Your next step as custodian")}</h2>
    <p className="mt-4 font-semibold" role="status">{t(custodianNext(study))}</p>
    <p className="mt-3 text-sm">{t("You alone verify participants, review portraits and seal this holdout. Do not share portraits, participant details or ratings with the Owner or anyone developing the model.")}</p>
  </section>;
}

/** Counts only, for the Owner and the custodian. */
export function HoldoutProgressPanel({study}: {study: CollectionStudy}) {
  const {t, locale} = useI18n();
  const p = study.holdout_progress;
  if (!p) return null;
  const rows: [string, string | number][] = [
    [t("Verified contributors"), p.verified_contributors],
    [t("Verified raters"), p.verified_raters],
    [t("Participants waiting for verification"), p.members_waiting],
    [t("Portraits waiting for review"), p.portraits_waiting],
    [t("People with an approved portrait"), p.subjects_with_portrait],
    [t("Approved portraits with enough ratings"), `${p.portraits_complete} / ${p.portraits_approved}`],
    [t("Ratings still needed for approved portraits"), p.ratings_missing],
    ...(p.portraits_superseded ? [[t("Portraits under an earlier consent, not counted"), p.portraits_superseded] as [string, number]] : []),
  ];
  return <section className="study-panel" aria-labelledby="holdout-progress-heading">
    <h3 id="holdout-progress-heading">{t("Holdout progress")}</h3>
    <p className="mt-4 font-semibold" id="holdout-progress-label">{t("{done} of {target} people have a portrait with at least {ratings} independent ratings", {done: p.subjects_complete, target: p.target_subjects, ratings: p.target_ratings})}</p>
    <progress className="mt-3 w-full" aria-labelledby="holdout-progress-label" max={p.target_subjects} value={Math.min(p.subjects_complete, p.target_subjects)} />
    <dl className="mt-4 space-y-2 text-sm">{rows.map(([label, value]) => <div key={label} className="flex justify-between gap-4"><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    {p.earliest_expiry && <p className="mt-4 text-sm">{t("The first approved portrait is deleted on {date}. Any deletion after sealing breaks the seal.", {date: new Date(p.earliest_expiry).toLocaleDateString(locale)})}</p>}
    <p className="mt-3 text-sm">{t("Counts only. Scores are never shown here. Skips, repeat checks and suspended participants do not count.")}</p>
  </section>;
}

type Run = (action: () => Promise<unknown>) => Promise<void>;
const digest = "[a-f0-9]{64}";

/** The custodian's two commitments for the sealed evaluator. No images, scores or results. */
export function HoldoutEvaluationPanel({study, run}: {study: CollectionStudy; run: Run}) {
  const {t, locale} = useI18n();
  const [plan, setPlan] = useState("");
  const [candidate, setCandidate] = useState("");
  const [consentReview, setConsentReview] = useState("");
  const [independence, setIndependence] = useState("");
  const [hours, setHours] = useState(4);
  const [ready, setReady] = useState(false);
  const e = study.holdout_progress?.evaluation;
  if (!e) return null;
  const path = `${base}/${study.id}/holdout-evaluation`;
  const register = () => accountRequest(`${path}/plan`, studySavedSchema, {idempotency_key: crypto.randomUUID(), plan_sha256: plan.trim(), candidate_manifest_sha256: candidate.trim()});
  const renewing = canRenewEvaluation(study);
  const approve = async () => {
    await accountRequest(`${path}/${renewing ? "renew" : "approve"}`, studySavedSchema, {idempotency_key: crypto.randomUUID(), plan_sha256: e.plan_sha256, candidate_manifest_sha256: e.candidate_manifest_sha256,
    seal_sha256: study.seal_sha256, consent_sha256: study.consent?.sha256, consent_review_reference: consentReview, independence_review_reference: independence,
    valid_until: new Date(Date.now() + hours * 3600_000).toISOString(), reviewed_evaluation_only: true});
    setReady(false);
    setConsentReview("");
    setIndependence("");
  };
  return <section className="study-panel" aria-labelledby="holdout-evaluation-heading">
    <h3 id="holdout-evaluation-heading">{t("Sealed evaluation")}</h3>
    <p className="mt-4 font-semibold">{t(evaluationStatus(study))}</p>
    {e.plan_sha256 && <p className="mt-3 text-sm break-all">{t("Plan SHA-256")}: <code>{e.plan_sha256}</code></p>}
    {e.candidate_manifest_sha256 && <p className="mt-2 text-sm break-all">{t("Candidate manifest SHA-256")}: <code>{e.candidate_manifest_sha256}</code></p>}
    {e.valid_until && <p className="mt-3 text-sm">{t("Latest approval expiry")} <time dateTime={e.valid_until}>{new Date(e.valid_until).toLocaleString(locale)}</time></p>}
    {e.approval_id && <p className="mt-2 text-sm break-all">{t("Approval audit reference")} <code>{e.approval_id}</code></p>}
    {e.previous_approval_id && <p className="mt-2 text-sm break-all">{t("Previous approval audit reference")} <code>{e.previous_approval_id}</code></p>}
    {canRegisterPlan(study) && <form className="study-form mt-5" onSubmit={event => {event.preventDefault(); if (confirm(t("Register this plan permanently? It can never be replaced."))) void run(register);}}>
      <p className="text-sm">{t("Check the private plan yourself, then enter its two fingerprints. Never paste the plan itself.")}</p>
      <label>{t("Plan SHA-256")}<input value={plan} onChange={event => setPlan(event.target.value)} pattern={digest} title={t("64 characters: digits and lower-case letters a to f")} autoComplete="off" spellCheck={false} required /></label>
      <label>{t("Candidate manifest SHA-256")}<input value={candidate} onChange={event => setCandidate(event.target.value)} pattern={digest} title={t("64 characters: digits and lower-case letters a to f")} autoComplete="off" spellCheck={false} required /></label>
      <button className="button-primary">{t("Register evaluation plan")}</button>
    </form>}
    {(canApproveEvaluation(study) || renewing) && <form className="study-form mt-5" onSubmit={event => {event.preventDefault(); if (confirm(t(renewing ? "Renew approval for the same sealed evaluation?" : "Approve one evaluation of this sealed holdout?"))) void run(approve);}}>
      <label>{t("Consent review reference")}<input value={consentReview} onChange={event => setConsentReview(event.target.value)} minLength={3} maxLength={200} required /></label>
      <label>{t("Independence review reference")}<input value={independence} onChange={event => setIndependence(event.target.value)} minLength={3} maxLength={200} required /></label>
      <label>{t("Approval length in hours (1–23)")}<input type="number" min={1} max={23} value={hours || ""} onChange={event => setHours(event.target.valueAsNumber || 0)} required /></label>
      <label className="flex items-start gap-3"><input type="checkbox" checked={ready} onChange={event => setReady(event.target.checked)} /><span>{t("I checked the consent and independence evidence, and the operator is ready to run the evaluation now.")}</span></label>
      <button className="button-primary" disabled={!ready}>{t(renewing ? "Renew evaluation approval" : "Approve one evaluation")}</button>
    </form>}
  </section>;
}
