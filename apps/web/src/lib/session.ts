// Server-only hint for which links to show. The cookie may be expired or revoked: never use
// this to authorize anything. The API authenticates every request itself.
const sessionCookie = "auvylen_session";

export function hasSession(cookies: {has: (name: string) => boolean}): boolean {
  return cookies.has(sessionCookie);
}
