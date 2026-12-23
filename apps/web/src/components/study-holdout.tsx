"use client";
import type {CollectionStudy} from "@auvylen/contracts";
import {useI18n} from "./i18n/provider";
import {custodianNext} from "@/lib/study-holdout";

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
