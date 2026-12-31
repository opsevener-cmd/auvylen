import type {NativeCheckResult, NativeRefusal, PhotoCheckResult, PhotoCheckStatus, PhotoModel, PhotoModelAvailability} from "@auvylen/contracts";
import {z} from "zod";
import {AccountError, csrfToken} from "./account-api";

export const photoCheckConsentVersion = "gemini-paid-v2";
export const criteria = ["lighting", "sharpness", "framing", "expression", "eye_contact", "background"] as const;
export const archetypes = ["hk_film_lead_90s", "indie_band_frontman", "old_money_weekend", "city_pop_album_cover",
  "film_camera_diary", "campus_drama_lead", "street_style_snap", "art_house_poster", "sunday_brunch_regular",
  "startup_keynote", "travel_vlogger", "late_night_jazz_bar"] as const;
/** English keys, translated in the UI. A style, never a person. */
export const archetypeLabels: Record<(typeof archetypes)[number], string> = {
  hk_film_lead_90s: "90s Hong Kong film lead", indie_band_frontman: "Indie band frontman",
  old_money_weekend: "Old-money weekend", city_pop_album_cover: "City-pop album cover",
  film_camera_diary: "Film-camera diary", campus_drama_lead: "Campus drama lead",
  street_style_snap: "Street-style snap", art_house_poster: "Art-house film poster",
  sunday_brunch_regular: "Sunday brunch regular", startup_keynote: "Startup keynote energy",
  travel_vlogger: "Travel vlogger", late_night_jazz_bar: "Late-night jazz bar",
};
/** The AI impression bands (owner copy). Chinese avoids "颜值打分". */
export const bandLabels: Record<1 | 2 | 3 | 4, string> = {1: "What🫣🤣", 2: "Average🧐", 3: "Attractive🥹", 4: "Striking😘🤩"};
const refusal = z.enum(["no_person", "not_a_photo", "cannot_analyse"]);
const count = z.number().int().min(0);
const score = z.number().int().min(1).max(10);
const lines = (max: number) => z.array(z.string().min(1).max(200)).max(max);

export const photoCheckStatusSchema: z.ZodType<PhotoCheckStatus> = z.object({
  available: z.boolean(), reason: z.enum(["ready", "disabled", "not_configured", "paid_tier_unconfirmed", "paused"]),
  consent_version: z.string(), consent_required: z.boolean(), free_checks_now: count, free_signup_remaining: count,
  next_free_on: z.iso.date().nullable(), credit_cost: count, credit_balance: count, roast_available: z.boolean(), max_photos: count,
});
export const photoCheckResultSchema: z.ZodType<PhotoCheckResult> = z.object({
  id: z.uuid(), engine: z.string(), model: z.string(), advanced: z.boolean(), prompt_version: z.string(), created_at: z.string(),
  funding: z.enum(["free_signup", "free_weekly", "credits", "owner"]), credits_charged: count,
  free_checks_now: count, next_free_on: z.iso.date().nullable(),
  photos: z.array(z.object({
    index: count, rank: count.nullable(), usable: z.boolean(), refusal_reason: refusal.nullable(),
    scores: z.object({lighting: score, sharpness: score, framing: score, expression: score, eye_contact: score, background: score}).nullable(),
    raw_score: z.number().min(1).max(10).nullable(), display_score: z.number().min(1).max(10).nullable(),
    tips: lines(2), quality_passed: z.boolean(),
    native_score: z.object({version: z.string().min(1), score: z.number().min(1).max(7)}).optional(),
    appearance: z.object({strengths: lines(3), flattering: lines(3), tips: lines(3),
      band: z.union([z.literal(1), z.literal(2), z.literal(3), z.literal(4)])}).nullable(),
    roast: z.object({lines: lines(2), vibe: z.enum(archetypes).nullable()}).nullable(),
  })).min(1).max(5),
});

export const nativeConsentVersion = "auvylen-v1-screened-v1";
const availability = z.enum(["ready", "disabled", "not_configured", "paid_tier_unconfirmed", "paused", "screening_unavailable", "not_installed", "not_approved"]);
const scale = z.tuple([z.number(), z.number()]);
export const photoModelsSchema: z.ZodType<PhotoModel[]> = z.array(z.object({
  slug: z.string(), kind: z.enum(["hosted", "native"]), version: z.string(), available: z.boolean(), reason: availability,
  consent_version: z.string(), consent_required: z.boolean(), scale: scale.nullable(),
}));
export const nativeResultSchema: z.ZodType<NativeCheckResult> = z.object({
  model: z.string(), version: z.string().min(1), scale, created_at: z.string(),
  photos: z.array(z.object({
    index: count, refusal_reason: z.enum(["no_person", "not_a_photo", "cannot_analyse", "low_quality"]).nullable(),
    score: z.number().nullable(), raw_score: z.number().nullable(),
  })).min(1).max(5),
}).refine(result => result.photos.every(photo => (photo.score === null) === (photo.refusal_reason !== null)
  && (photo.score === null || (photo.score >= result.scale[0] && photo.score <= result.scale[1]))));

/** Entrances in display order. A future model is one more entry (English keys, translated in the UI). */
export const photoModelCopy: Record<string, {name: string; maker: string; summary: string}> = {
  gemini: {name: "Gemini photo check", maker: "Made by Google", summary: "Ranks your photos, gives tips on each one and tells you what suits you."},
  "auvylen-v1": {name: "Auvylen V1", maker: "Made by Auvylen", summary: "Our own model estimates how attractive a portrait may look to viewers, from 1 to 7. Gemini first checks that each photo can be scored."},
};
/** Users see one plain state; the exact cause is for the operator. */
export function modelState(reason: PhotoModelAvailability): string {
  if (reason === "ready") return "Available";
  if (reason === "paused") return "Paused until tomorrow";
  return "Not available right now";
}
export const nativeRefusals: Record<NativeRefusal, string> = {
  no_person: "We couldn't find a person in this photo.", not_a_photo: "This doesn't look like a photo.", cannot_analyse: "We can't analyse this photo.",
  low_quality: "This photo isn't clear enough to score. Try a sharper photo in good light.",
};

/** Plain-language messages for the server's fixed error codes (English keys, translated in the UI). */
export const photoCheckErrors: Record<string, string> = {
  photo_check_unavailable: "Photo check is not available right now.",
  photo_check_paused: "Photo checks are paused until tomorrow. Please come back then.",
  photo_check_consent_required: "Please read and accept the photo check terms first.",
  photo_check_confirmation_required: "Please confirm that this is you and you're 18 or older.",
  photo_check_insufficient_credits: "You've used your free checks. Add Credits on your Account page to keep going.",
  photo_check_invalid_photos: "Use 1 to 5 JPEG or PNG photos.",
  photo_check_too_large: "These photos are too large. Try fewer or smaller photos.",
  photo_check_busy: "Photo check is busy. Wait a few seconds and try again.",
  photo_check_in_progress: "Your check is still running. Wait a few seconds, then get your result.",
  photo_check_provider_failed: "The photo check didn't finish. You weren't charged. Please try again.",
  native_check_unavailable: "Auvylen V1 is not available right now.",
  native_check_paused: "Photo checks are paused until tomorrow. Please come back then.",
  native_check_daily_limit: "You've reached today's limit for Auvylen V1. Please come back tomorrow.",
  native_check_consent_required: "Please read and accept the Auvylen V1 terms first.",
  native_check_failed: "Auvylen V1 couldn't finish. No score was given. Please try again.",
  photo_check_blocked: "We can't analyse these photos. Use clear photos of just you.",
};

export function photoCheckError(status: number, body: string): AccountError {
  let detail: unknown;
  try {detail = (JSON.parse(body) as {detail?: unknown}).detail;} catch { /* Not JSON */ }
  if (typeof detail === "string" && Object.hasOwn(photoCheckErrors, detail)) return new AccountError(status, photoCheckErrors[detail]);
  const fallback: Record<number, string> = {
    401: "Sign in to check your photos.", 403: "Request could not be verified. Reload and try again.",
    413: "These photos are too large. Try fewer or smaller photos.", 429: "Too many attempts. Please try again later.",
  };
  return new AccountError(status, fallback[status] ?? "Service temporarily unavailable.");
}

export async function photoCheckRequest<T>(path: string, schema: z.ZodType<T>, body?: object, options: {key?: string; timeout?: number} = {}): Promise<T> {
  try {
    const headers: Record<string, string> = {};
    if (body !== undefined) {headers["X-CSRF-Token"] = await csrfToken(); headers["Content-Type"] = "application/json";}
    if (options.key) headers["Idempotency-Key"] = options.key;
    const response = await fetch(`/api/v1/photo-check${path}`, {
      method: body === undefined ? "GET" : "POST", credentials: "same-origin", cache: "no-store",
      headers, body: body === undefined ? undefined : JSON.stringify(body),
      signal: options.timeout ? AbortSignal.timeout(options.timeout) : undefined,
    });
    if (!response.ok) throw photoCheckError(response.status, await response.text().catch(() => ""));
    return schema.parse(await response.json());
  } catch (error) {
    if (error instanceof AccountError) throw error;
    throw new AccountError(0, "The response could not be verified. Check your connection and retry safely.");
  }
}

export const photoTypes = ["image/jpeg", "image/png"];
/** The photos to keep from a file picker, and a message when some were left out. */
export function pickPhotos(files: readonly File[], max: number): {photos: File[]; problem: string} {
  const supported = files.filter(file => photoTypes.includes(file.type));
  const problem = supported.length < files.length ? "Some files were left out. Use JPEG or PNG photos."
    : supported.length > max ? "You can check up to 5 photos at a time." : "";
  return {photos: supported.slice(0, max), problem};
}

/** One at a time: decoding five full-size phone photos at once can exhaust a phone's memory. */
export async function preparePhotos(files: readonly File[], shrink: (file: File) => Promise<string> = shrinkPhoto): Promise<string[]> {
  const photos: string[] = [];
  for (const file of files) {
    try {photos.push(await shrink(file));}
    catch {throw new Error("One of these photos could not be opened. Use JPEG or PNG photos.");}
  }
  return photos;
}

/** Downscale in the browser so uploads stay small; the server re-checks every photo. */
export async function shrinkPhoto(file: File, longEdge = 1024): Promise<string> {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, longEdge / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  const context = canvas.getContext("2d");
  if (!context) throw new Error("Canvas unavailable");
  context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  const dataUrl = canvas.toDataURL("image/jpeg", 0.85);
  return dataUrl.slice(dataUrl.indexOf(",") + 1);
}
