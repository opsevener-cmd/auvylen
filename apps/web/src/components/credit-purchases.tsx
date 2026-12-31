"use client";
import {useI18n} from "@/components/i18n/provider";

import Link from "next/link";
import {useCallback, useEffect, useState} from "react";
import type {CreditPack, CreditPurchase} from "@auvylen/contracts";
import {pollWhileVisible} from "@/lib/polling";
import {creditPacks, creditPurchase, finalStatus, formatPrice, isTestPack, purchaseIdPattern, startCheckout} from "@/lib/purchase-api";

const buttonClass = "rounded-md bg-[#253e34] px-5 py-3 text-white disabled:opacity-50";
const testBadge = "ml-2 rounded bg-amber-100 px-2 py-0.5 text-xs font-medium uppercase tracking-wide text-amber-900";

function message(error: unknown) {return error instanceof Error ? error.message : "Request failed.";}

/** Account page section. Hidden entirely when the API reports purchases disabled (404). */
export function BuyCredits() {
  const {t, locale} = useI18n();
  const [packs, setPacks] = useState<CreditPack[] | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    creditPacks().then(value => {if (!cancelled) setPacks(value);})
      .catch(error => {if (!cancelled) {setPacks([]); setError(message(error));}});
    return () => {cancelled = true;};
  }, []);
  // Going back from Stripe can restore this page exactly as it was left, with Buy disabled.
  useEffect(() => {
    const restored = (event: PageTransitionEvent) => {if (event.persisted) setBusy(null);};
    window.addEventListener("pageshow", restored);
    return () => window.removeEventListener("pageshow", restored);
  }, []);
  if (packs === null) return null;
  if (!packs.length && !error) return null;
  const testMode = packs.length > 0 && packs.every(isTestPack);
  return <section aria-labelledby="buy-credits-title" className="mt-8">
    <h3 id="buy-credits-title" className="text-lg">{t("Buy Credits")}{testMode && <span className={testBadge}>{t("Test mode")}</span>}</h3>
    {testMode && <p className="mt-3 text-sm">{t("Test mode: no real money is charged. Pay with Stripe's test card 4242 4242 4242 4242, any future expiry date and any CVC.")}</p>}
    <ul className="mt-4 space-y-3">{packs.map(pack => <li key={pack.slug} className="flex flex-wrap items-center justify-between gap-4 rounded-md border border-black/10 p-4">
      <span>{t("{count} Credits", {count: pack.credits})} · {formatPrice(pack.price_amount, pack.currency, locale)}{isTestPack(pack) && !testMode && <span className={testBadge}>{t("Test mode")}</span>}</span>
      <button type="button" className={buttonClass} disabled={busy !== null} onClick={async () => {
        setBusy(pack.slug); setError("");
        try {
          const checkout = await startCheckout(pack.slug);
          window.location.assign(checkout.checkout_url);
        } catch (error) {setError(message(error)); setBusy(null);}
      }}>{busy === pack.slug ? t("Opening Checkout…") : t("Buy")}</button>
    </li>)}</ul>
    {error && <p role="alert" className="mt-4">{t(error)}</p>}
  </section>;
}

const POLL_INTERVAL = 2000;
const POLL_ATTEMPTS = 30;

/**
 * Return page after Stripe Checkout. The redirect's result= parameter proves nothing:
 * Credits are shown as added only when the API reports PAID (set by the verified webhook).
 */
export function PurchaseStatus({purchaseId, cancelled}: {purchaseId: string | null; cancelled: boolean}) {
  const {t, locale} = useI18n();
  const [purchase, setPurchase] = useState<CreditPurchase | null>(null);
  const [error, setError] = useState("");
  const [timedOut, setTimedOut] = useState(false);
  const [round, setRound] = useState(0);
  const valid = purchaseId !== null && purchaseIdPattern.test(purchaseId);
  const retry = useCallback(() => {setTimedOut(false); setError(""); setRound(value => value + 1);}, []);
  useEffect(() => {
    if (!valid) return;
    let attempts = 0;
    let active = true;
    const check = async () => {
      attempts += 1;
      const value = await creditPurchase(purchaseId);
      if (!active) return false;
      setPurchase(value);
      if (finalStatus(value.status)) return false;
      // A cancelled return leaves the session open until it expires; one check is enough.
      if (cancelled || attempts >= POLL_ATTEMPTS) {setTimedOut(true); return false;}
      return true;
    };
    const failed = (error: unknown) => {if (active) setError(message(error));};
    let stop = () => {};
    check().then(next => {if (next && active) stop = pollWhileVisible(check, failed, POLL_INTERVAL);}).catch(failed);
    return () => {active = false; stop();};
  }, [valid, purchaseId, cancelled, round]);

  const heading = <h1 className="text-3xl font-medium">{t("Credit purchase")}{purchase && <span className={testBadge}>{t("Test mode")}</span>}</h1>;
  if (!valid) return <section className="max-w-xl">{heading}<p role="alert" className="mt-6">{t("This purchase could not be found.")}</p><AccountLink/></section>;
  let status: React.ReactNode;
  if (error) status = <p role="alert">{t(error)}</p>;
  else if (!purchase) status = <p role="status">{t("Checking payment status…")}</p>;
  else if (purchase.status === "PAID") status = <p role="status" className="text-xl">{t("Payment confirmed. {count} Credits were added to your account.", {count: purchase.credits})}</p>;
  else if (purchase.status === "EXPIRED") status = <p role="status">{t("This Checkout session expired. No payment was taken and no Credits were added.")}</p>;
  else if (purchase.status === "FAILED") status = <p role="status">{t("The payment did not complete. No Credits were added.")}</p>;
  else if (cancelled) status = <p role="status">{t("You left Checkout before paying. No Credits were added.")}</p>;
  else if (timedOut) status = <p role="status">{t("Payment is still being confirmed. Credits are added only after Stripe confirms the payment; this can take a few minutes for some payment methods.")}</p>;
  else status = <p role="status">{t("Waiting for Stripe to confirm the payment…")}</p>;
  return <section className="max-w-xl">
    {heading}
    {purchase && <p className="mt-4">{t("{count} Credits", {count: purchase.credits})} · {formatPrice(purchase.price_amount, purchase.currency, locale)}</p>}
    <div className="mt-6">{status}</div>
    {(timedOut || error) && purchase?.status !== "PAID" && <button type="button" className={`mt-6 ${buttonClass}`} onClick={retry}>{t("Check again")}</button>}
    <AccountLink/>
  </section>;
}

function AccountLink() {
  const {t} = useI18n();
  return <Link href="/account#credits" className="mt-8 inline-block underline">{t("Back to Credits")}</Link>;
}
