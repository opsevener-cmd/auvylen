"use client";
import {useI18n} from "@/components/i18n/provider";

import Link from "next/link";
import {useCallback, useEffect, useState} from "react";
import {useRouter} from "next/navigation";
import {z} from "zod";
import type {Account, CreditProduct} from "@auvylen/contracts";
import {AccountError, accountDeleteSchema, accountRequest, accountSchema, creditProductsSchema, redemptionSchema, sessionSchema} from "@/lib/account-api";
import {analysisSchema} from "@/lib/api-schemas";
import {logFailure} from "@/lib/logging";
import {researchStatusSchema} from "@/lib/research-api";
import {authHref, safeNext} from "@/lib/safe-next";
import {BuyCredits} from "@/components/credit-purchases";
import {LoadFailed} from "@/components/sign-in-prompt";

const inputClass = "mt-2 w-full rounded-md border border-black/20 bg-white p-3";
const buttonClass = "mt-6 rounded-md bg-[#253e34] px-5 py-3 text-white disabled:opacity-50";

function message(error: unknown) {return error instanceof Error ? error.message : "Request failed.";}

/** `next` comes from the URL, so it is always passed through safeNext before use. */
export function AuthPage({mode, next}: {mode: "register" | "login"; next?: string}) {
  const {t} = useI18n();
  const router = useRouter();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  return <section className="max-w-md">
    <h1 className="text-3xl font-medium">{mode === "register" ? t("Create account") : t("Sign in")}</h1>
    <form className="mt-8 space-y-5" onSubmit={async event => {
      event.preventDefault(); setBusy(true); setError("");
      const form = new FormData(event.currentTarget);
      try {
        await accountRequest(`/auth/${mode}`, sessionSchema, {
          login_identifier: String(form.get("identifier")), password: String(form.get("password")),
        });
        router.push(safeNext(next)); router.refresh();
      } catch (error) {setError(message(error));} finally {setBusy(false);}
    }}>
      <label className="block">{t("Username or email-like identifier")}<input name="identifier" required minLength={3} maxLength={120} autoComplete="username" className={inputClass}/></label>
      <label className="block">{t("Password")}<input name="password" type="password" required minLength={12} maxLength={128} autoComplete={mode === "register" ? "new-password" : "current-password"} className={inputClass}/></label>
      <button disabled={busy} className={buttonClass}>{mode === "register" ? t("Create account") : t("Sign in")}</button>
    </form>
    {error && <p role="alert" className="mt-5">{t(error)}</p>}
    <p className="mt-6 text-sm">{t("Use 12–128 characters. Pilot accounts have no email verification or self-service password recovery. Keep your credentials safe.")}</p>
    <Link className="mt-6 inline-block underline" href={authHref(mode === "register" ? "login" : "register", next)}>{mode === "register" ? t("Already have an account? Sign in") : t("Create account")}</Link>
  </section>;
}

function useAccount() {
  const [account, setAccount] = useState<Account | null>(null);
  const [error, setError] = useState("");
  const [signedOut, setSignedOut] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [version, setVersion] = useState(0);
  const retry = useCallback(() => {setLoaded(false); setError(""); setVersion(value => value + 1);}, []);
  useEffect(() => {
    let cancelled = false;
    accountRequest("/account", accountSchema).then(value => {
      if (!cancelled) {setAccount(value); setSignedOut(false);}
    }).catch(error => {
      if (cancelled) return;
      setSignedOut(error instanceof AccountError && error.status === 401); setError(message(error));
    }).finally(() => {
      if (!cancelled) setLoaded(true);
    });
    return () => {cancelled = true;};
  }, [version]);
  return {account, setAccount, error, loaded, signedOut, retry};
}

/** An outage must not look like being signed out: only a 401 asks the user to sign in. */
function AccountUnavailable({signedOut, error, retry, next}: {signedOut: boolean; error: string; retry: () => void; next: string}) {
  const {t} = useI18n();
  if (!signedOut) return <LoadFailed message={error} retry={retry}/>;
  return <section className="max-w-md"><h1 className="text-3xl font-medium">{t("Your account")}</h1><p className="mt-6">{t("Sign in to see your account.")}</p>
    <p className="mt-5 flex flex-wrap items-center gap-5"><Link href={authHref("login", next)} className="button-primary">{t("Sign in")}</Link><Link href={authHref("register", next)} className="underline">{t("Create account")}</Link></p></section>;
}

export function AccountPage({historyOnly = false, showAnalyses = false}: {historyOnly?: boolean; showAnalyses?: boolean}) {
  const {t} = useI18n();
  const {account, setAccount, error, loaded, signedOut, retry} = useAccount();
  const router = useRouter();
  const [logoutError, setLogoutError] = useState("");
  if (!loaded) return <p>{t("Loading account…")}</p>;
  if (!account) return <AccountUnavailable signedOut={signedOut} error={error} retry={retry} next={historyOnly ? "/history" : "/account"}/>;
  return <section className="max-w-2xl">
    <h1 className="text-3xl font-medium">{historyOnly ? t("Analysis history") : t("Your account")}</h1>
    {!historyOnly && <>
      <p className="mt-5">{account.user.login_identifier}{account.user.role === "owner" ? t(" · OWNER") : ""}</p>
      <div className="mt-5 flex flex-wrap gap-x-5 gap-y-2">{account.user.role === "owner" && <Link href="/owner" className="underline">{t("Owner dashboard")}</Link>}{showAnalyses && <Link href="/analyze" className="underline">{t("Run Analysis")}</Link>}<Link href="/research/studies" className="underline">{t("Human rating studies")}</Link><ResearchLinks/></div>
      {/* Credits and redemption live here rather than in the main navigation. */}
      <section id="credits" aria-labelledby="credits-title" className="mt-10 scroll-mt-24">
        <h2 id="credits-title" className="text-xl">{t("Credits")}</h2>
        <p className="mt-4 text-2xl">{account.user.role === "owner" ? t("Owner access · No Credit charge") : t("Balance: {value0} Credits", {value0: account.wallet.balance})}</p>
        <BuyCredits/>
        <RedeemForm onRedeemed={balance => setAccount({...account, wallet: {...account.wallet, balance}})}/>
        <h3 className="mt-8 text-lg">{t("Recent credit transactions")}</h3>
        <ul className="mt-4 divide-y divide-black/10">{account.wallet.transactions.map(entry => <li key={entry.id} className="py-3">
          {entry.amount > 0 ? "+" : ""}{entry.amount} · {t(entry.transaction_type)} {t("· Balance")} {entry.balance_after}
        </li>)}</ul>
        {!account.wallet.transactions.length && <p className="mt-3">{t("No credit transactions yet.")}</p>}
      </section>
    </>}
    {showAnalyses && <>
      <h2 className="mt-10 text-xl">{t("Recent analyses")}</h2>
      <ul className="mt-4 space-y-3">{account.analyses.map(analysis => <li key={analysis.id}><Link href={`/result/${analysis.id}?funding=credits`} className="underline">{t("Synthetic analysis ·")} {t(analysis.status)}</Link></li>)}</ul>
      {!account.analyses.length && <p className="mt-3">{t("No analyses yet.")}</p>}
    </>}
    {!historyOnly && <button className={buttonClass} onClick={async () => {
      try {await accountRequest("/auth/logout", z.object({logged_out: z.boolean()}), {}); router.push("/login"); router.refresh();}
      catch (error) {setLogoutError(message(error));}
    }}>{t("Sign out")}</button>}
    {logoutError && <p role="alert" className="mt-4">{t(logoutError)}</p>}
    {!historyOnly && account.user.role === "user" && <DeleteAccount/>}
  </section>;
}

/** Only for accounts the API reports as authorized. The API still checks every research request. */
function ResearchLinks() {
  const {t} = useI18n();
  const [authorized, setAuthorized] = useState(false);
  useEffect(() => {
    let active = true;
    accountRequest("/research/status", researchStatusSchema).then(status => {if (active) setAuthorized(status.authorized);})
      .catch(error => logFailure("research_status_failed", error, "WARNING")); // The rest of the page still works.
    return () => {active = false;};
  }, []);
  if (!authorized) return null;
  return <><Link href="/research/preferences" className="underline">{t("Personal research")}</Link><Link href="/research" className="underline">{t("Research workspace")}</Link></>;
}

function DeleteAccount() {
  const {t} = useI18n();
  const router = useRouter();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  return <details className="mt-14 rounded-md border border-red-200 p-5">
    <summary className="cursor-pointer text-lg">{t("Delete account")}</summary>
    <p className="mt-4">{t("This permanently deletes your username, password, Credits balance and test records (photo checks and analysis results). You will be signed out and cannot recover the account.")}</p>
    <p className="mt-3">{t("Photos you uploaded voluntarily (study portraits and personal research images) are kept unless you tick the box below. Kept photos are still removed when their retention period ends.")}</p>
    <form className="mt-5 max-w-md" onSubmit={async event => {
      event.preventDefault(); setBusy(true); setError("");
      const form = new FormData(event.currentTarget);
      try {
        await accountRequest("/account/delete", accountDeleteSchema, {
          password: String(form.get("password")), confirmation: String(form.get("confirmation")),
          delete_photos: form.get("delete_photos") === "on",
        });
        router.push("/"); router.refresh();
      } catch (error) {setError(message(error)); setBusy(false);}
    }}>
      <label className="block">{t("Password")}<input name="password" type="password" required maxLength={128} autoComplete="current-password" className={inputClass}/></label>
      <label className="mt-4 block">{t("Type DELETE to confirm")}<input name="confirmation" required pattern="DELETE" autoComplete="off" spellCheck={false} className={inputClass}/></label>
      <label className="mt-4 flex items-start gap-3"><input name="delete_photos" type="checkbox" className="mt-1"/><span>{t("I agree to also delete the photos I uploaded")}</span></label>
      <button disabled={busy} className="mt-6 rounded-md bg-red-700 px-5 py-3 text-white disabled:opacity-50">{t("Permanently delete my account")}</button>
    </form>
    {error && <p role="alert" className="mt-5">{t(error)}</p>}
  </details>;
}

function RedeemForm({onRedeemed}: {onRedeemed: (balance: number) => void}) {
  const {t} = useI18n();
  const [feedback, setFeedback] = useState("");
  const [busy, setBusy] = useState(false);
  return <>
    <form className="mt-6 max-w-md" onSubmit={async event => {
      event.preventDefault(); const formElement = event.currentTarget;
      const code = String(new FormData(formElement).get("code"));
      setBusy(true); setFeedback("");
      try {
        const result = await accountRequest("/redeem", redemptionSchema, {code});
        onRedeemed(result.balance);
        setFeedback(String(result.credits_added)); formElement.reset();
      } catch (error) {setFeedback(message(error));} finally {setBusy(false);}
    }}>
      <p>{t("Enter the code you received after purchase.")}</p>
      <label className="mt-4 block">{t("Redemption Code")}<input name="code" required maxLength={40} autoComplete="off" spellCheck={false} className={inputClass}/></label>
      <button disabled={busy} className={buttonClass}>{t("Redeem")}</button>
    </form>
    {feedback && <p role="status" className="mt-5">{/^\d+$/.test(feedback) ? t("{count} Credits added", {count: feedback}) : t(feedback)}</p>}
  </>;
}

/** Standalone page kept for reuse; /redeem now redirects to the Account page's Credits section. */
export function RedeemPage() {
  const {t} = useI18n();
  const {account, setAccount, error, loaded, signedOut, retry} = useAccount();
  if (!loaded) return <p>{t("Loading account…")}</p>;
  if (!account) return <AccountUnavailable signedOut={signedOut} error={error} retry={retry} next="/account"/>;
  return <section className="max-w-md">
    <h1 className="text-3xl font-medium">{t("Redeem Code")}</h1>
    <p className="mt-5">{t("Balance:")} {account.wallet.balance} {t("Credits")}</p>
    <RedeemForm onRedeemed={balance => setAccount({...account, wallet: {...account.wallet, balance}})}/>
  </section>;
}

export function AccountAnalyze({children}: {children: React.ReactNode}) {
  const {t} = useI18n();
  const {account, loaded} = useAccount();
  const [products, setProducts] = useState<CreditProduct[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  // Retain the same key after a network failure. An explicit new run gets a new key.
  const [requestKey, setRequestKey] = useState<string | null>(null);
  const router = useRouter();
  useEffect(() => {
    if (account) accountRequest("/credit-products", creditProductsSchema).then(setProducts).catch(error => setError(message(error)));
  }, [account]);
  if (!loaded) return <p>{t("Loading…")}</p>;
  if (!account) return <><p className="mb-8"><Link href="/login" className="underline">{t("Sign in")}</Link> {t("to use Credits, or")} <Link href="/register" className="underline">{t("create an account")}</Link>.</p>{children}</>;
  const product = products[0];
  return <section className="max-w-xl">
    <h1 className="text-3xl font-medium">{t("Auvylen Analysis")}</h1>
    <p className="mt-6 text-xl">{account.user.role === "owner" ? t("Owner · No Credit charge") : t("Balance: {value0} Credits", {value0: account.wallet.balance})}</p>
    {product && <>
      <p className="mt-5">{t(product.credit_cost === 1 ? "Cost: {count} Credit" : "Cost: {count} Credits", {count: product.credit_cost})}</p>
      <p className="mt-5">{t("Development / Synthetic Result. No photo or real facial model is used.")}</p>
      {!product.available ? <p className="mt-5">{t("Synthetic analysis is unavailable in production.")}</p> : <button className={buttonClass} disabled={busy} onClick={async () => {
        setBusy(true); setError(""); const key = requestKey ?? crypto.randomUUID(); setRequestKey(key);
        try {
          const analysis = await accountRequest("/credit-analyses", analysisSchema, {product_slug: product.slug, idempotency_key: key});
          router.push(`/result/${analysis.id}?funding=credits`);
        } catch (error) {setError(message(error));} finally {setBusy(false);}
      }}>{t("Run Analysis")}</button>}
    </>}
    {error && <p role="alert" className="mt-5">{t(error)}</p>}
    {account.user.role === "owner" ? <Link href="/owner" className="mt-8 inline-block underline">{t("Owner dashboard")}</Link> : <Link href="/account#credits" className="mt-8 inline-block underline">{t("Redeem Code")}</Link>}
  </section>;
}
