/** Where to go after signing in: a same-site path from ?next=, otherwise the account page. */
export function safeNext(value: string | null | undefined, fallback = "/account"): string {
  if (!value || value.length > 512) return fallback;
  // Only plain same-origin paths: no scheme, no protocol-relative "//", no backslash tricks.
  if (!value.startsWith("/") || value.startsWith("//") || /[\\\u0000-\u001f]/.test(value)) return fallback;
  try {
    const url = new URL(value, "https://auvylen.invalid");
    if (url.origin !== "https://auvylen.invalid") return fallback;
    return `${url.pathname}${url.search}${url.hash}`;
  } catch {
    return fallback;
  }
}

/** A /login link that brings the user back to the current page afterwards. */
export function loginHref(current: string): string {
  return `/login?next=${encodeURIComponent(safeNext(current, "/"))}`;
}
