import {AccountError} from "./account-api";
import {photoCheckErrors} from "./photo-check-api";

/** One photo check as sent. Repeating it with the same key and body never charges twice. */
export type Attempt = {key: string; body: object};
/** Long enough for the slowest check; after that the same attempt can be asked for again. */
const checkTimeout = 150_000;
/** Body and options for photoCheckRequest; the same attempt always gives the same request. */
export const request = ({key, body}: Attempt) => [body, {key, timeout: checkTimeout}] as const;
export const connectionLost = "The connection dropped before your result arrived. Your photos are still here, and the same check is never charged twice.";

// The server answers these only when it holds no result for the attempt and charged nothing.
const settled = new Set(["photo_check_provider_failed", "photo_check_blocked", "photo_check_paused", "photo_check_insufficient_credits"].map(code => photoCheckErrors[code]));

const known = new Set(Object.values(photoCheckErrors));

/** Whether a result may still be waiting on the server after this failure. */
export function mayHaveResult(failure: unknown, before: boolean): boolean {
  if (!(failure instanceof AccountError)) return before;
  if (settled.has(failure.message)) return false;
  if (failure.message === photoCheckErrors.photo_check_in_progress) return true;
  if (known.has(failure.message)) return before;
  // No answer or a gateway error. Anything else (such as a sign-in that expired between
  // tries) says nothing about the check, so keep what was known.
  return before || failure.status === 0 || failure.status >= 502;
}

export function failureMessage(failure: unknown): string {
  if (failure instanceof AccountError && failure.status === 0) return connectionLost;
  return failure instanceof Error ? failure.message : "Service temporarily unavailable.";
}
