import type {CreditCheckout, CreditPack, CreditPurchase} from "@auvylen/contracts";
import {z} from "zod";
import {AccountError, accountRequest} from "./account-api";

// Stripe Checkout Credit packs (test mode only). The browser never sends a price and never
// treats the Stripe redirect as proof of payment: only a PAID status from the API counts.

const whole = z.number().int().min(0).max(Number.MAX_SAFE_INTEGER);
const currency = z.string().regex(/^[A-Za-z]{3}$/);
export const purchaseIdPattern = /^cp_[0-9a-f]{32}$/;

export const creditPacksSchema: z.ZodType<CreditPack[]> = z.array(z.object({
  slug: z.string(), name: z.string(), credits: whole, price_amount: whole, currency,
}));
/** Only ever redirect to Stripe's hosted Checkout, whatever the response says. */
export const creditCheckoutSchema: z.ZodType<CreditCheckout> = z.object({
  public_purchase_id: z.string().regex(purchaseIdPattern),
  checkout_url: z.string().refine(value => {
    try {
      const url = new URL(value);
      return url.protocol === "https:" && url.hostname === "checkout.stripe.com" && url.username === "" && url.password === "";
    } catch {return false;}
  }),
});
export const creditPurchaseSchema: z.ZodType<CreditPurchase> = z.object({
  public_purchase_id: z.string().regex(purchaseIdPattern),
  status: z.enum(["CREATED", "PENDING", "PAID", "EXPIRED", "FAILED"]),
  credits: whole, price_amount: whole, currency,
  created_at: z.string(), paid_at: z.string().nullable(),
});

/** Test-mode packs are named credits-*-test. Live packs need an owner decision first. */
export const isTestPack = (pack: Pick<CreditPack, "slug">) => /^credits-.+-test$/.test(pack.slug);

/** Lists packs, or null when purchases are disabled (the API answers 404). */
export async function creditPacks(): Promise<CreditPack[] | null> {
  try {
    return await accountRequest("/credit-packs", creditPacksSchema);
  } catch (error) {
    if (error instanceof AccountError && error.status === 404) return null;
    throw error;
  }
}

export function startCheckout(packSlug: string): Promise<CreditCheckout> {
  return accountRequest("/credit-checkout", creditCheckoutSchema, {pack_slug: packSlug});
}

export function creditPurchase(publicPurchaseId: string): Promise<CreditPurchase> {
  if (!purchaseIdPattern.test(publicPurchaseId)) return Promise.reject(new AccountError(404, "This purchase could not be found."));
  return accountRequest(`/credit-purchases/${publicPurchaseId}`, creditPurchaseSchema);
}

export const finalStatus = (status: CreditPurchase["status"]) => status === "PAID" || status === "EXPIRED" || status === "FAILED";

/** Integer minor units to a display price, using the currency's own number of decimals. */
export function formatPrice(amount: number, currencyCode: string, locale = "en"): string {
  const code = currencyCode.toUpperCase();
  const format = new Intl.NumberFormat(locale, {style: "currency", currency: code});
  const digits = format.resolvedOptions().maximumFractionDigits ?? 2;
  return format.format(amount / 10 ** digits);
}
