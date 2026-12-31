// Signed-out visitors must find sign-in, and come back to where they were.
import {beforeEach, describe, expect, it, vi} from "vitest";
import type {ReactNode} from "react";
import {renderToStaticMarkup} from "react-dom/server";
import {AuthPage} from "@/components/account-pages";
import {HomePage} from "@/components/home-page";
import {LanguageProvider} from "@/components/i18n/provider";
import {ResearchGuide} from "@/components/research-guide";
import {SignInPrompt} from "@/components/sign-in-prompt";
import {SiteShell} from "@/components/site-shell";
import {features} from "@/lib/features";
import {hasSession} from "@/lib/session";
import NotFound from "./not-found";
import PageError from "./error";

let pathname = "/";
vi.mock("next/navigation", async original => ({
  ...await original<typeof import("next/navigation")>(), usePathname: () => pathname, useRouter: () => ({push() {}, refresh() {}}),
}));
const html = (node: ReactNode, locale: "en" | "zh-CN" = "en") => renderToStaticMarkup(<LanguageProvider initialLocale={locale}>{node}</LanguageProvider>);
const hrefs = (markup: string) => [...markup.matchAll(/href="([^"]*)"/g)].map(match => match[1]);
beforeEach(() => {pathname = "/";});

describe("signed-out journey", () => {
  it("offers sign-in and registration on the home page, leading to the photo check", () => {
    const markup = html(<HomePage/>);
    expect(hrefs(markup)).toEqual(expect.arrayContaining(["/photo-check", "/register?next=%2Fphoto-check", "/login?next=%2Fphoto-check"]));
    expect(markup).toContain("How a photo check works");
  });
  it("shows neither once signed in", () => {
    const links = hrefs(html(<HomePage signedIn/>));
    expect(links.filter(href => href.includes("?next="))).toEqual([]);
  });
  it("names Sign in or Account in the navigation and keeps the current page", () => {
    const shell = (signedIn: boolean) => hrefs(html(<SiteShell pilot={false} features={features()} signedIn={signedIn}>x</SiteShell>));
    expect(shell(true)).toContain("/account");
    expect(shell(false)).not.toContain("/account");
    expect(shell(false)).toContain("/login?next=%2Fphoto-check");
    pathname = "/research/studies";
    expect(shell(false)).toContain("/login?next=%2Fresearch%2Fstudies");
  });
  it("carries the destination between sign-in and registration, but never an unsafe one", () => {
    expect(hrefs(html(<AuthPage mode="login" next="/photo-check/gemini"/>))).toEqual(["/register?next=%2Fphoto-check%2Fgemini"]);
    expect(hrefs(html(<AuthPage mode="register" next="//evil.example"/>))).toEqual(["/login"]);
    expect(hrefs(html(<SignInPrompt next="/photo-check/gemini"/>))).toEqual(["/login?next=%2Fphoto-check%2Fgemini", "/register?next=%2Fphoto-check%2Fgemini"]);
  });
  it("only uses the session cookie as a hint", () => {
    expect(hasSession(new Map([["auvylen_session", "x"]]))).toBe(true);
    expect(hasSession(new Map([["auvylen_csrf", "x"]]))).toBe(false);
  });
});

describe("research stays out of the visitor's way", () => {
  it("is absent from the home page and the main menu, whose links are for everyone", () => {
    const menu = hrefs(html(<SiteShell pilot={false} features={features()}>x</SiteShell>).match(/<nav.*?<\/nav>/)![0]);
    expect(menu).toEqual(["/", "/photo-check", "/research/studies", "/account"]);
    expect(hrefs(html(<HomePage/>)).filter(href => href.startsWith("/research"))).toEqual([]);
  });
  it("keeps the nine-step guide, on the Research workspace", () => {
    expect(html(<ResearchGuide/>).match(/class="step-number"/g)).toHaveLength(9);
  });
  it("marks the section being read, not only its first page", () => {
    pathname = "/photo-check/gemini";
    expect(html(<SiteShell pilot={false} features={features()}>x</SiteShell>)).toMatch(/aria-current="page"[^>]*href="\/photo-check"/);
  });
});

describe("error pages", () => {
  it("are translated and never show the error text", () => {
    expect(html(<NotFound/>)).toContain("Page not found");
    const failed = html(<PageError error={new Error("postgresql://secret")} retry={() => {}}/>, "zh-CN");
    expect(failed).toContain("重试");
    expect(failed).not.toContain("postgresql");
  });
});
