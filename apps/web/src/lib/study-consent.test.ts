import {readFileSync} from "node:fs";
import {join} from "node:path";
import {describe, expect, it} from "vitest";
import {studyConsentEn, studyConsentZh} from "./study-consent";

const doc = readFileSync(join(__dirname, "../../../../docs/phase7a/consent.md"), "utf8");

describe("Phase 7A sample consent", () => {
  it("matches the reviewed document exactly", () => {
    expect(doc).toContain("```text\n" + studyConsentEn + "\n```");
    expect(doc).toContain("```text\n" + studyConsentZh + "\n```");
  });
  it("covers commercial use, documented adult age, withdrawal and retention in both languages", () => {
    for (const phrase of ["commercial, paid service", "aged 18 or over", "Your age is never guessed", "Withdrawal and deletion", "Retention:", "1-5 rating"]) expect(studyConsentEn).toContain(phrase);
    for (const phrase of ["商业付费服务", "年满 18 周岁", "绝不会根据面部外貌推测年龄", "退出与删除", "保存期限", "1-5 分"]) expect(studyConsentZh).toContain(phrase);
  });
  it("keeps operator values as placeholders the API refuses for real studies", () => {
    for (const text of [studyConsentEn, studyConsentZh]) expect(text).toMatch(/\[[^\]\n]{2,80}\]/);
  });
});
