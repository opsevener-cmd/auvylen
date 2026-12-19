import type {Account, AccountDeleteResult, CreditProduct, RedemptionResult} from "@auvylen/contracts";
import {z} from "zod";
import {studyErrors} from "./studies-api";
import {analysisSchema} from "./api-schemas";

const credits = z.number().int().min(0).max(Number.MAX_SAFE_INTEGER);
export const accountSchema: z.ZodType<Account> = z.object({
  user: z.object({public_user_id: z.string(), login_identifier: z.string(), role: z.enum(["user", "owner"])}),
  wallet: z.object({balance: credits, transactions: z.array(z.object({
    id: z.uuid(), amount: z.number().int(), transaction_type: z.string(),
    balance_after: credits, created_at: z.string(),
  }))}), analyses: z.array(analysisSchema),
});
export const creditProductsSchema: z.ZodType<CreditProduct[]> = z.array(z.object({
  slug: z.string(), name: z.string(), credit_cost: credits, available: z.boolean(),
}));
export const redemptionSchema: z.ZodType<RedemptionResult> = z.object({credits_added: credits, balance: credits});
export const accountDeleteSchema: z.ZodType<AccountDeleteResult> = z.object({erased: z.literal(true), photos_deleted: z.boolean()});
export const sessionSchema = z.object({
  user: z.object({public_user_id: z.string(), login_identifier: z.string(), role: z.enum(["user", "owner"])}), csrf_token: z.string(),
});

export class AccountError extends Error {
  constructor(public status: number, message: string) {super(message);}
}

export async function accountRequest<T>(path: string, schema: z.ZodType<T>, body?: object): Promise<T> {
  try {
    const headers: Record<string, string> = {};
    if (body !== undefined) {
      headers["X-CSRF-Token"] = await csrfToken();
      headers["Content-Type"] = "application/json";
    }
    const response = await fetch(`/api/v1${path}`, {
      method: body === undefined ? "GET" : "POST", credentials: "same-origin", cache: "no-store",
      headers, body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (!response.ok) {
      throw requestError(path, response.status, await response.text().catch(() => ""));
    }
    return schema.parse(await response.json());
  } catch (error) {
    if (error instanceof AccountError) throw error;
    throw new AccountError(0, "The response could not be verified. Check your connection and retry safely.");
  }
}

export async function csrfToken(): Promise<string> {
  try {
    const response = await fetch("/api/v1/auth/csrf", {cache: "no-store", credentials: "same-origin"});
    if (!response.ok) throw new AccountError(response.status, "Service temporarily unavailable.");
    return z.object({csrf_token: z.string()}).parse(await response.json()).csrf_token;
  } catch (error) {
    if (error instanceof AccountError) throw error;
    throw new AccountError(0, "Service temporarily unavailable.");
  }
}

export const freshOwnerSignIn = "For safety, previews need a recent Owner sign-in. Sign in again, then retry.";

function serverDetail(responseBody: string): unknown {
  try {return (JSON.parse(responseBody) as {detail?: unknown}).detail;} catch {return undefined;}
}

/** Only map exact known server error codes; never expose arbitrary error bodies. */
export function requestError(path: string, status: number, responseBody = ""): AccountError {
    if (path.startsWith("/research/studies")) {
      const detail = serverDetail(responseBody);
      if (typeof detail === "string" && Object.hasOwn(studyErrors, detail)) return new AccountError(status, studyErrors[detail]);
      const fallback: Record<number, string> = {401: "Sign in to participate in a private study.", 403: "This study action is not authorized. Check your sign-in and permissions.", 404: "This study item is unavailable or you do not have access.", 413: "Image upload exceeds the size limit.", 422: "Check the study fields and required confirmations.", 429: "Too many study requests. Wait a moment and retry safely."};
      return new AccountError(status, fallback[status] ?? "Service temporarily unavailable.");
    }

    if (path.startsWith("/research/native-preview")) {
      const detail = status === 403 ? serverDetail(responseBody) : undefined;
      const forbidden: Record<string, string> = {
        "Fresh Owner sign-in required for this operation": freshOwnerSignIn,
        "Owner authorization required": "Only the Owner can use the native research preview.",
        "CSRF validation failed": "Request verification expired or failed. Refresh this page and try again.",
        "Request origin rejected": "Request origin rejected. Open the private Codespaces URL directly and retry.",
      };
      const native: Record<number, string> = {
        401: "Sign in as the Owner to use the native research preview.",
        403: typeof detail === "string" && forbidden[detail] ? forbidden[detail] : "Request could not be verified. Reload and try again.",
        404: "That preview request has expired or was deleted. Nothing was kept.",
        409: "This request conflicts with an earlier preview. Choose the photograph again.",
        413: "Image upload exceeds the size limit.",
        415: "Choose a JPEG or PNG image.",
        422: "Use a JPEG or PNG of one adult, at least 224 pixels on the shorter side, and confirm the statement.",
        429: "Too many preview requests or the research queue is full. Wait a moment, then retry with the same photograph.",
        503: "The research preview is disabled or its reviewed checkpoint is no longer valid. No score was generated.",
      };
      return new AccountError(status, native[status] ?? "Service temporarily unavailable.");
    }
    if (status === 403 && (path.startsWith("/research/preferences") || path.startsWith("/research/aesthetic"))) {
      let detail: unknown;
      try {detail = (JSON.parse(responseBody) as {detail?: unknown}).detail;} catch { /* Not JSON */ }
      if (detail === "Research access required") return new AccountError(status, "Research permission is not enabled for this account.");
      if (detail === "CSRF validation failed") return new AccountError(status, "Request verification expired or failed. Refresh this page and try again.");
      if (detail === "Request origin rejected") return new AccountError(status, "Request origin rejected. Open the private Codespaces URL directly and retry.");
    }
    if (path === "/credit-checkout" || path === "/credit-packs" || path.startsWith("/credit-purchases/")) {
      const purchase: Record<number, string> = {
        401: "Sign in required or invalid credentials.",
        403: "Request could not be verified. Reload and try again.",
        404: path === "/credit-checkout" ? "This Credit pack is no longer available." : path === "/credit-packs" ? "Credit purchases are unavailable." : "This purchase could not be found.",
        422: "Choose a Credit pack and try again.",
        429: "Too many attempts. Please try again later.",
        502: "The payment provider is unavailable. No payment was taken. Try again.",
      };
      return new AccountError(status, purchase[status] ?? "Service temporarily unavailable.");
    }
    if (path === "/account/delete") {
      const deletion: Record<number, string> = {
        403: "Password is incorrect, or this account cannot be deleted. Reload and try again.",
        409: "This account has already been deleted.",
        422: "Enter your password and type DELETE to confirm.",
        429: "Too many attempts. Please try again later.",
      };
      return new AccountError(status, deletion[status] ?? "Service temporarily unavailable.");
    }
    const messages: Record<number, string> = {
      400: "Code is invalid, expired or already used.", 401: "Sign in required or invalid credentials.",
      403: "Request could not be verified. Reload and try again.",
      404: "This service is unavailable.",
      409: path === "/auth/register" ? "Account could not be created with this identifier." : "Insufficient Credits or conflicting request.",
      422: "Check the fields and try again.", 429: "Too many attempts. Please try again later.",
    };
    const preferenceMessages: Record<number, string> = {
      403: "Research access or request verification required.",
      404: "Dataset or image is unavailable, expired or deleted.",
      409: "The selected data/model is unavailable, archived, excluded or pending deletion.",
      413: "Image upload exceeds the size limit.",
      422: "Check consent, images and rating scale. Training needs 8 ratings, 5 independent groups and varied scores in the training split.",
      429: "Upload capacity, request rate or private storage quota reached. Try again later.",
    };
    const aestheticMessages: Record<number, string> = {
      403: "Research access or request verification required.",
      404: "This analysis is unavailable or was deleted.",
      409: "This request conflicts with an earlier analysis. Choose the photograph again.",
      413: "Image upload exceeds the size limit.",
      415: "Choose a JPEG or PNG image.",
      422: "Check the confirmations and use a clear JPEG/PNG photograph of one adult, at least 224 pixels on the shorter side.",
      429: "Upload capacity or request rate reached. Try again later.",
      503: "Aesthetic scoring is unavailable: no validated model is installed.",
    };
    if (path.startsWith("/research/aesthetic")) return new AccountError(status, aestheticMessages[status] ?? messages[status] ?? "Service temporarily unavailable.");
    return new AccountError(status, (path.startsWith("/research/preferences") ? preferenceMessages[status] : undefined)
      ?? messages[status] ?? "Service temporarily unavailable.");
}
