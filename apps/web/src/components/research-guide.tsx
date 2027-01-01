"use client";
import Link from "next/link";
import {EditorialPortrait} from "./editorial-portrait";
import {useI18n} from "./i18n/provider";
const steps = [
  ["Sign in to your space", "Create an account or sign in. Research access must be enabled by the operator; Owner access is included.", "/register"],
  ["Create a private project", "Choose a name for your research question. Projects keep related datasets together.", "/research/preferences"],
  ["Create your first dataset", "Record the source, license and retention period. Choose one rating scale you can use consistently.", "/research/preferences"],
  ["Upload authorized adult photographs", "Use JPEG or PNG files you have permission to study. Confirm that every subject is an adult aged 18 or older.", "/research/preferences"],
  ["Identify the same person", "Use the same group identifier for every photograph of one person, so training and validation stay separate.", "/research/preferences"],
  ["Rate what you prefer", "Use your own consistent scale. Save each rating, skip uncertain images and revisit any score.", "/research/preferences"],
  ["Compare two photographs", "Optionally choose which photograph you prefer. Pairwise choices are saved separately and do not currently train the rating model.", "/research/preferences"],
  ["Train a personal model", "Start with at least 8 rated images across 5 independent groups. Each training run creates a version you can review.", "/research/preferences"],
  ["Explore a new prediction", "Upload a new photograph, select a ready model and request a personal rating. Treat the result as an estimate of your labels.", "/research/preferences"],
];

/** Nine steps through personal research, for the Research workspace. */
export function ResearchGuide() {
  const {t} = useI18n();
  return <section className="home-section guide-section" id="guide"><div className="section-heading"><p className="eyebrow">{t("Your first research journey")}</p><h2>{t("Start small. Learn as you go.")}</h2><p className="mt-6 text-[#63706a]">{t("You do not need a machine-learning background. Follow these nine steps; your saved datasets and annotations let you return whenever you like.")}</p><p className="mt-4 text-sm">{t("Private photographs require sign-in and ownership checks. Choose a retention period of 1–90 days. Archiving pauses changes; deleting blocks access immediately and schedules stored files for removal. Backup retention is managed separately.")}</p><EditorialPortrait variant="onboarding"/></div><ol className="guide-list">{steps.map(([title, explanation, href], i) => <li key={title}><span className="step-number">{String(i + 1).padStart(2, "0")}</span><div><h3>{t(title)}</h3><p>{t(explanation)}</p></div><Link href={href} aria-label={t("Open step: {step}", {step: t(title)})}><svg aria-hidden="true" focusable="false" viewBox="0 0 16 16" width="14" height="14" className="inline-block align-middle" fill="none" stroke="currentColor" strokeWidth="1.25"><path d="M3 13 13 3M3 3h10v10"/></svg></Link></li>)}</ol></section>;
}
