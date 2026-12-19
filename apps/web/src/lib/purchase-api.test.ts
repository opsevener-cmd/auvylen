import {afterEach, describe, expect, it, vi} from "vitest";
import {allowedApiPath} from "./api-proxy-policy";
import {creditCheckoutSchema, creditPacks, creditPurchase, finalStatus, formatPrice, isTestPack, startCheckout} from "./purchase-api";

afterEach(() => vi.unstubAllGlobals());
const id = `cp_${"a".repeat(32)}`;
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), {status});

describe("Stripe Checkout Credit packs", () => {
  it("hides the feature when the API reports it disabled", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json({detail: "Credit purchases are unavailable"}, 404)));
    await expect(creditPacks()).resolves.toBeNull();
  });
  it("lists packs with integer minor-unit prices only", async () => {
    const pack = {slug: "credits-10-test", name: "10 Credits", credits: 10, price_amount: 199, currency: "GBP"};
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json([pack])));
    await expect(creditPacks()).resolves.toEqual([pack]);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json([{...pack, price_amount: 1.99}])));
    await expect(creditPacks()).rejects.toThrow("could not be verified");
  });
  it("sends only the pack slug with CSRF and same-origin credentials", async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(json({csrf_token: "csrf"}))
      .mockResolvedValueOnce(json({public_purchase_id: id, checkout_url: "https://checkout.stripe.com/c/pay/cs_test_1"}));
    vi.stubGlobal("fetch", fetcher);
    await expect(startCheckout("credits-10-test")).resolves.toMatchObject({public_purchase_id: id});
    expect(fetcher.mock.calls[1][0]).toBe("/api/v1/credit-checkout");
    expect(fetcher.mock.calls[1][1]).toMatchObject({method: "POST", credentials: "same-origin",
      headers: {"X-CSRF-Token": "csrf"}, body: JSON.stringify({pack_slug: "credits-10-test"})});
  });
  it("redirects only to Stripe's hosted Checkout over HTTPS", () => {
    for (const url of ["http://checkout.stripe.com/x", "https://checkout.stripe.com.evil.test/x", "https://evil.test/x", "javascript:alert(1)", "https://u:p@checkout.stripe.com/x"]) {
      expect(creditCheckoutSchema.safeParse({public_purchase_id: id, checkout_url: url}).success, url).toBe(false);
    }
  });
  it("maps provider failure and missing packs to safe messages", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(json({csrf_token: "csrf"})).mockResolvedValueOnce(json({detail: "private"}, 502)));
    await expect(startCheckout("x")).rejects.toThrow("No payment was taken");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(json({csrf_token: "csrf"})).mockResolvedValueOnce(json({detail: "private"}, 404)));
    await expect(startCheckout("x")).rejects.toThrow("no longer available");
  });
  it("never requests a malformed purchase id and treats only PAID, EXPIRED and FAILED as final", async () => {
    const fetcher = vi.fn();
    vi.stubGlobal("fetch", fetcher);
    await expect(creditPurchase("../account")).rejects.toThrow("could not be found");
    expect(fetcher).not.toHaveBeenCalled();
    expect(["PAID", "EXPIRED", "FAILED"].every(status => finalStatus(status as never))).toBe(true);
    expect(finalStatus("PENDING")).toBe(false);
    expect(finalStatus("CREATED")).toBe(false);
  });
  it("formats minor units by currency and labels test packs", () => {
    expect(formatPrice(199, "GBP")).toBe("£1.99");
    expect(formatPrice(500, "JPY")).toBe("¥500");
    expect(isTestPack({slug: "credits-10-test"})).toBe(true);
    expect(isTestPack({slug: "credits-10"})).toBe(false);
  });
  it("lets the development proxy reach only the exact purchase routes", () => {
    for (const path of ["v1/credit-packs", "v1/credit-checkout", `v1/credit-purchases/${id}`]) expect(allowedApiPath(path), path).toBe(true);
    for (const path of ["v1/credit-purchases", "v1/credit-purchases/cp_1", `v1/credit-purchases/${id}/x`, "v1/payments/webhooks/stripe"]) expect(allowedApiPath(path), path).toBe(false);
  });
});
