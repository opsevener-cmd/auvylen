"use client";
import Link from "next/link";
import {EditorialPortrait} from "./editorial-portrait";
import {useI18n} from "./i18n/provider";
import {authHref} from "@/lib/safe-next";
const checkSteps = [
  ["1", "Choose 1 to 5 photos", "Only photos of yourself, and only if you're 18 or older."],
  ["2", "See which one works best", "Your photos are ranked on lighting, sharpness, framing, expression, eye contact and background."],
  ["3", "Get tips you can use", "Short tips for the next shot. Clear photos also get feedback on what suits you."],
];
export function HomePage({signedIn = false}: {signedIn?: boolean}) {
  const {t} = useI18n();
  return <div className="home-page">
    <section className="hero hero--editorial"><div className="hero-copy"><p className="eyebrow">{t("Photo check for adults")}</p><h1>{t("Understand Beauty.")}<br/><em>{t("Discover Your Aesthetic.")}</em></h1><p className="hero-intro">{t("Find out which of your photos works best, and how to make the next one better.")}</p><div className="hero-actions"><Link href="/photo-check" className="button-primary">{t("Check your photos")} <Arrow/></Link>{signedIn ? <a className="button-secondary" href="#photo-check">{t("How it works")} <Arrow down/></a> : <Link href={authHref("register", "/photo-check")} className="button-secondary">{t("Create account")}</Link>}</div>
      {!signedIn && <p className="mt-5 text-sm">{t("Already have an account?")} <Link className="underline" href={authHref("login", "/photo-check")}>{t("Sign in")}</Link></p>}<div className="hero-trust"><span>{t("Adults only")}</span><span>{t("Only photos of yourself")}</span><span>{t("Auvylen deletes your photos after the result")}</span></div></div>
      <EditorialPortrait variant="hero"/>
    </section>
    <section className="home-section" id="photo-check"><div className="section-heading"><p className="eyebrow">{t("Photo check")}</p><h2>{t("How a photo check works")}</h2></div><ol className="feature-grid feature-grid--three">{checkSteps.map(([number, title, description]) => <li className="feature-card" key={number}><span className="feature-number" aria-hidden="true">{number}</span><h3>{t(title)}</h3><p>{t(description)}</p></li>)}</ol>
      <p className="mt-10"><Link href="/photo-check" className="button-primary">{t("Check your photos")} <Arrow/></Link></p></section>
    <section className="privacy-banner"><div className="privacy-copy"><p className="eyebrow">{t("Your privacy")}</p><h2>{t("Auvylen deletes your photos after the result")}</h2><p>{t("Photo checks use Google's Gemini API (paid tier). Google doesn't train its models on your photos, and keeps requests for up to 55 days, only to prevent abuse and meet legal requirements. Auvylen deletes the photos once your result is ready.")}</p></div><Link href="/photo-check" className="button-primary">{t("Check your photos")} <Arrow/></Link></section>
  </div>;
}

function Arrow({down = false}: {down?: boolean}) {
  return <svg aria-hidden="true" focusable="false" viewBox="0 0 16 16" width="14" height="14" className="inline-block align-middle" fill="none" stroke="currentColor" strokeWidth="1.25"><path d={down ? "M8 2v12m-5-5 5 5 5-5" : "M3 13 13 3M3 3h10v10"}/></svg>;
}
