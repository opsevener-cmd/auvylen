import {readFileSync} from "node:fs";
import {join} from "node:path";
import {describe, expect, it} from "vitest";
import type {CollectionStudy, HoldoutEvaluationState, HoldoutProgress} from "@auvylen/contracts";
import {translate} from "./i18n/catalog";
import {holdoutConsentEn, holdoutConsentZh} from "./study-consent-holdout";
import {canApproveEvaluation, canRegisterPlan, canRenewEvaluation, canSeal, custodianNext, evaluationStatus, ownerHoldoutNext} from "./study-holdout";
import {allowedApiPath} from "./api-proxy-policy";
import {studyErrors, studySchema} from "./studies-api";

const id = "12345678-1234-4234-9234-123456789abc";
const evaluation: HoldoutEvaluationState = {available: true, stage: "registered", plan_sha256: "a".repeat(64), candidate_manifest_sha256: "b".repeat(64), valid_until: null, approval_id: null, previous_approval_id: null};
const progress: HoldoutProgress = {evaluation, portraits_superseded: 0, target_subjects: 30, target_ratings: 5, custodian_ready: true, members_waiting: 0, verified_contributors: 0, verified_raters: 0, portraits_waiting: 0, portraits_approved: 0, subjects_with_portrait: 0, portraits_complete: 0, subjects_complete: 0, ratings_missing: 0, seal_broken: false, earliest_expiry: null};
const consent = {id, version: 1, sha256: "a".repeat(64), text_en: "", text_zh: "", contact_en: "", contact_zh: "", rights_reference: "", created_at: ""};
const make = (over: Partial<CollectionStudy> = {}, counts: Partial<HoldoutProgress> = {}): CollectionStudy => ({id, title: "Holdout", partition: "holdout", status: "OPEN", fixture_only: false, retention_days: 90, can_manage: true, can_administer: false, is_custodian: true, consent, memberships: [], members: [], photos: [], seal_sha256: null, revision: 0, photo_count: 0, rating_count: 0, holdout_progress: {...progress, ...counts}, ...over});
const full = {subjects_complete: 30, portraits_complete: 30};

describe("holdout campaign guidance", () => {
  it("sends the custodian to waiting work first, then to the Owner", () => {
    expect(custodianNext(make({}, {members_waiting: 1, portraits_waiting: 2}))).toContain("verify the participants");
    expect(custodianNext(make({}, {portraits_waiting: 2}))).toContain("review the portraits");
    expect(custodianNext(make({}, full))).toContain("Ask the Owner to close");
    expect(custodianNext(make({can_manage: false}))).toContain("accept it as custodian");
  });
  it("never sends the Owner to an export or to participant review", () => {
    for (const status of ["DRAFT", "OPEN", "PAUSED", "CLOSED", "SEALED"]) for (const counts of [{}, full])
      expect(ownerHoldoutNext(make({status}, counts))).not.toMatch(/export|Approve new|verify the participants waiting/);
    expect(ownerHoldoutNext(make({status: "DRAFT"}, {custodian_ready: false}))).toContain("ask the custodian");
  });
  it("offers sealing only for a closed holdout that reached its target, or a fixture", () => {
    expect(canSeal(make({status: "CLOSED"}, full))).toBe(true);
    expect(canSeal(make({status: "OPEN"}, full))).toBe(false);
    expect(canSeal(make({status: "CLOSED"}, {...full, subjects_complete: 29}))).toBe(false);
    expect(canSeal(make({status: "CLOSED"}, {...full, seal_broken: true}))).toBe(false);
    expect(canSeal(make({status: "CLOSED", can_manage: false}, full))).toBe(false);
    expect(canSeal(make({status: "CLOSED", fixture_only: true}, {portraits_complete: 1, subjects_complete: 1}))).toBe(true);
  });
  it("asks for the plan before collection and the approval only after sealing", () => {
    const none = {evaluation: {...evaluation, stage: "none" as const}};
    const off = {evaluation: {...evaluation, stage: "none" as const, available: false}};
    expect(custodianNext(make({status: "DRAFT"}, none))).toContain("register the evaluation plan");
    expect(ownerHoldoutNext(make({status: "DRAFT"}, none))).toContain("register the evaluation plan");
    expect(ownerHoldoutNext(make({status: "DRAFT"}, off))).toContain("switched off");
    expect(ownerHoldoutNext(make({status: "DRAFT", fixture_only: true}, off))).toContain("Open collection");
    expect(canRegisterPlan(make({}, none))).toBe(true);
    for (const blocked of [make({photo_count: 1}, none), make({}, off), make({}), make({can_manage: false}, none), make({status: "CLOSED"}, none)]) expect(canRegisterPlan(blocked)).toBe(false);
    expect(evaluationStatus(make({photo_count: 1}, none))).toContain("never be evaluated");
    const sealed = {status: "SEALED", seal_sha256: "c".repeat(64)};
    expect(canApproveEvaluation(make(sealed, full))).toBe(true);
    for (const blocked of [make({status: "CLOSED"}, full), make({...sealed, can_manage: false}, full), make(sealed, {...full, seal_broken: true}), make(sealed, none), make(sealed, {evaluation: {...evaluation, stage: "approved"}})]) expect(canApproveEvaluation(blocked)).toBe(false);
  });
  it("offers renewal only to the custodian on a sealed holdout with expired approval", () => {
    const sealed = {status: "SEALED", seal_sha256: "c".repeat(64)};
    const expired = {evaluation: {...evaluation, stage: "expired" as const, valid_until: "2026-01-01T00:00:00Z"}};
    expect(canRenewEvaluation(make(sealed, expired))).toBe(true);
    expect(canApproveEvaluation(make(sealed, expired))).toBe(false);
    expect(canRenewEvaluation(make({...sealed, can_manage: false}, expired))).toBe(false);
    expect(canRenewEvaluation(make(sealed, {...expired, seal_broken: true}))).toBe(false);
    expect(canRenewEvaluation(make(sealed, {evaluation: {...expired.evaluation, available: false}}))).toBe(false);
    for (const stage of ["approved", "started", "completed"] as const) {
      expect(canRenewEvaluation(make(sealed, {evaluation: {...evaluation, stage}}))).toBe(false);
    }
  });
  it("lets the website reach custody commitments, never an evaluation run", () => {
    const path = `v1/research/studies/${id}/holdout-evaluation`;
    expect([`${path}/plan`, `${path}/approve`, `${path}/renew`].every(allowedApiPath)).toBe(true);
    expect([path, `${path}/run`, `${path}/report`, `${path}/readiness`, `${path}/renew/x`].some(allowedApiPath)).toBe(false);
  });
  it("translates every hint and dynamic label", () => {
    const hints = new Set<string>([
      "You accepted the new consent version.", "Your custodian consent is saved. Tell the Owner that collection can open.",
      "I authorize the processing, human ratings, model testing and uses described in this exact consent version, including any commercial use it states. I do not authorize public display.",
      "I have not taken part in any earlier Auvylen portrait or rating study and, as far as I know, no photo of me was used in one."]);
    for (const status of ["DRAFT", "OPEN", "PAUSED", "CLOSED", "SEALED"]) for (const can_manage of [true, false]) for (const c of [consent, null])
      for (const counts of [{}, full, {seal_broken: true}, {custodian_ready: false}, {members_waiting: 1}, {portraits_waiting: 1},
        ...(["none", "approved", "expired", "started", "completed"] as const).flatMap(stage => [true, false].map(available => ({evaluation: {...evaluation, stage, available}}))),
        {evaluation: {...evaluation, stage: "approved" as const, approval_id: id, previous_approval_id: id}}])
        for (const memberships of [[], [{id, role: "custodian", active: false, approved: false, verification_reference: null}]]) {
          const study = make({status, can_manage, consent: c, memberships}, counts);
          hints.add(ownerHoldoutNext(study)); hints.add(custodianNext(study)); hints.add(evaluationStatus(study));
        }
    for (const [code, message] of Object.entries(studyErrors)) if (/holdout|evaluation|custod/.test(code)) hints.add(message);
    for (const hint of hints) expect(translate("zh-CN", hint), hint).not.toBe(hint);
  });
  it("accepts older API responses without the new fields", () => {
    const old: Record<string, unknown> = {...make()};
    delete old.holdout_progress; delete old.is_custodian;
    expect(studySchema.parse(old)).toMatchObject({holdout_progress: null, is_custodian: false});
  });
});

describe("holdout sample consent", () => {
  const doc = readFileSync(join(__dirname, "../../../../docs/phase7a/holdout-consent.md"), "utf8");
  it("matches the document and stays inside the API limit", () => {
    for (const text of [holdoutConsentEn, holdoutConsentZh]) {
      expect(doc).toContain("```text\n" + text + "\n```");
      expect(text.length).toBeLessThan(12000);
      expect(text).toMatch(/\[[^\]\n]{2,80}\]/);
    }
  });
  it("limits use to testing and keeps the core protections", () => {
    expect(holdoutConsentEn).toContain("not used to train the model");
    expect(holdoutConsentEn).not.toContain("train and test");
    for (const phrase of ["aged 18 or over", "Your age is never guessed", "Withdrawal and deletion", "Retention:"]) expect(holdoutConsentEn).toContain(phrase);
    for (const phrase of ["不会用于训练模型", "年满 18 周岁", "退出与删除", "保存期限"]) expect(holdoutConsentZh).toContain(phrase);
  });
});
