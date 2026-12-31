import {afterEach, describe, expect, it, vi} from "vitest";
import {z} from "zod";
import {AccountError} from "./account-api";
import {connectionLost, failureMessage, mayHaveResult} from "./photo-check-attempt";
import {photoCheckError, photoCheckRequest} from "./photo-check-api";
import zh from "./i18n/zh-CN.json";

const coded = (status: number, detail: string) => photoCheckError(status, JSON.stringify({detail}));

describe("a photo check whose response was lost", () => {
  it("can be asked for again after no answer, a gateway error or while it still runs", () => {
    for (const failure of [new AccountError(0, "x"), photoCheckError(502, "<html>"), photoCheckError(504, ""), coded(409, "photo_check_in_progress")]) {
      expect(mayHaveResult(failure, false)).toBe(true);
    }
  });
  it("is over once the server says that nothing was charged", () => {
    for (const failure of [coded(503, "photo_check_provider_failed"), coded(422, "photo_check_blocked"), coded(503, "photo_check_paused"), coded(409, "photo_check_insufficient_credits")]) {
      expect(mayHaveResult(failure, true)).toBe(false);
    }
  });
  it("keeps what was known after an unrelated failure", () => {
    for (const failure of [coded(429, "photo_check_busy"), coded(503, "photo_check_unavailable"), photoCheckError(401, ""), photoCheckError(403, ""), new Error("local")]) {
      expect(mayHaveResult(failure, true)).toBe(true);
      expect(mayHaveResult(failure, false)).toBe(false);
    }
  });
  it("explains itself in both languages", () => {
    expect(failureMessage(new AccountError(0, "x"))).toBe(connectionLost);
    expect(failureMessage(coded(429, "photo_check_busy"))).toContain("busy");
    for (const key of [connectionLost, coded(409, "photo_check_in_progress").message]) expect(Object.hasOwn(zh, key), key).toBe(true);
  });
});

describe("the request key", () => {
  afterEach(() => vi.unstubAllGlobals());
  it("is sent only when given", async () => {
    const fetched = vi.fn(async (url: string, init?: RequestInit) => {void init; return Response.json(url.endsWith("/csrf") ? {csrf_token: "t"} : {});});
    vi.stubGlobal("fetch", fetched);
    await photoCheckRequest("/analyses", z.object({}), {}, {key: "k", timeout: 1000});
    await photoCheckRequest("/consent", z.object({}), {});
    const posts = fetched.mock.calls.filter(([url]) => !url.endsWith("/csrf")).map(([, init]) => init!);
    expect((posts[0].headers as Record<string, string>)["Idempotency-Key"]).toBe("k");
    expect(posts[0].signal).toBeInstanceOf(AbortSignal);
    expect(posts[1].headers).not.toHaveProperty("Idempotency-Key");
  });
});
