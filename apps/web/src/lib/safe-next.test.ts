import {describe, expect, it} from "vitest";
import {authHref, loginHref, safeNext} from "./safe-next";

describe("post-login redirect", () => {
  it("returns to same-site paths, including the selected study", () => {
    expect(safeNext("/research/studies?study=0b6f6c1e-0000-4000-8000-000000000000")).toBe("/research/studies?study=0b6f6c1e-0000-4000-8000-000000000000");
    expect(loginHref("/research/studies?study=abc")).toBe("/login?next=%2Fresearch%2Fstudies%3Fstudy%3Dabc");
  });
  it("refuses other sites and odd paths", () => {
    for (const bad of [null, "", "https://evil.example/", "//evil.example", "/\\evil.example", "javascript:alert(1)", "research", "/a\nb"]) {
      expect(safeNext(bad)).toBe("/account");
    }
  });
});

describe("sign-in and registration links", () => {
  it("keeps a safe destination and drops anything else", () => {
    expect(authHref("register", "/photo-check/gemini")).toBe("/register?next=%2Fphoto-check%2Fgemini");
    for (const next of [undefined, null, "", "https://evil.example", "//evil.example", "/\\evil.example"]) {
      expect(authHref("login", next)).toBe("/login");
    }
  });
});
