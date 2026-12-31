"use client";
import Link from "next/link";
import {usePathname} from "next/navigation";
import {useState} from "react";
import {useI18n} from "./i18n/provider";
import type {Features} from "@/lib/features";
import {authHref} from "@/lib/safe-next";
/** Back to the page they were reading; from the home or sign-in pages, on to the photo check. */
const signInNext = (pathname: string) => ["/", "/login", "/register"].includes(pathname) ? "/photo-check" : pathname;

/** `signedIn` only chooses between the Account and Sign in links. The API decides access. */
export function SiteShell({children, pilot, features, signedIn = true}: {children: React.ReactNode; pilot: boolean; features: Features; signedIn?: boolean}) {
  const {locale, setLocale, t} = useI18n();
  const [open, setOpen] = useState(false);
  const pathname = usePathname();
  // The main menu is for everyone. Credits and, for accounts with access, research are on the
  // Account page; preview features are linked from there and from the Research workspace.
  const links = [["/", "Home"], ["/photo-check", "Photo check"], ["/research/studies", "Studies"],
    signedIn ? ["/account", "Account"] : [authHref("login", signInNext(pathname)), "Sign in"]];
  const current = (href: string) => pathname === href || (href !== "/" && pathname.startsWith(`${href}/`));
  return <>
    <a href="#main" className="skip-link">{t("Skip to content")}</a>
    <header className="site-header"><div className="header-inner">
      <Link href="/" className="wordmark" aria-label="Auvylen"><span className="brand-mark" aria-hidden="true">a</span>Auvylen<span className="brand-dot">.</span></Link>
      <button type="button" className="menu-toggle" aria-expanded={open} aria-controls="main-nav" onClick={() => setOpen(!open)}>{t(open ? "Close menu" : "Menu")}</button>
      <nav id="main-nav" aria-label={t("Main navigation")} className={open ? "main-nav is-open" : "main-nav"}>{links.map(([href, label]) => <Link key={href} href={href} onClick={() => setOpen(false)} aria-current={current(href) ? "page" : undefined}>{t(label)}</Link>)}</nav>
      <div className="language-switch" role="group" aria-label={t("Language")}><button lang="zh-CN" aria-pressed={locale === "zh-CN"} onClick={() => setLocale("zh-CN")}>中文</button><span aria-hidden="true">/</span><button lang="en" aria-pressed={locale === "en"} onClick={() => setLocale("en")}>English</button></div>
    </div></header>
    <div className="site-content">{pilot && <aside className="pilot-note">{t("Private pilot · Synthetic analysis is available for development testing only.")}</aside>}
      <main id="main" tabIndex={-1}>{children}</main>
      <footer className="site-footer"><div><Link href="/" className="wordmark">Auvylen.</Link><p>{t("Your perspective. Your private space.")}</p></div><div><Link href="/status">{t("System status")}</Link>{features.syntheticAnalysis && <Link href="/history">{t("Analysis history")}</Link>}<Link href="/#photo-check">{t("How it works")}</Link></div><p>{t("Personal preferences, never objective beauty.")}</p></footer>
    </div>
  </>;
}
