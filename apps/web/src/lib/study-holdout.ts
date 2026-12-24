import type {CollectionStudy} from "@auvylen/contracts";

/** What the Owner should do next in a holdout. The Owner never verifies people or portraits here. */
export function ownerHoldoutNext(study: CollectionStudy): string {
  const p = study.holdout_progress;
  if (!study.consent) return "Next: publish the consent (open “Publish a new consent version” below).";
  if (p?.seal_broken) return "The seal is no longer valid because some of its data is no longer available. Do not evaluate it. It cannot be resealed; start a new study if you need a replacement.";
  if (study.status === "SEALED") return "This holdout is sealed. Keep a copy of the seal below outside this server.";
  if (study.status === "CLOSED") return targetReached(study)
    ? "Collection is closed. The custodian now seals the holdout."
    : "Collection is closed below its target. Reopen collection, or leave it unsealed.";
  if (study.status !== "OPEN" && p?.custodian_ready && !study.fixture_only && p.evaluation.stage === "none") return p.evaluation.available
    ? "Next: ask the custodian to register the evaluation plan. Real collection cannot open before that."
    : "Real holdout evaluation is switched off on this server. Real collection cannot open until the operator completes its separate review and the custodian registers a plan.";
  if (study.status !== "OPEN") return p?.custodian_ready
    ? "Next: press “Open collection”. Anyone signed in can then read the consent and join."
    : "Next: ask the custodian to sign in, open this study and accept the consent. Collection cannot open before that.";
  return targetReached(study)
    ? "The target is reached. Agree with the custodian, then press “Close collection”."
    : "Collecting. The custodian verifies participants and portraits; you see counts only.";
}

/** What the custodian should do next. */
export function custodianNext(study: CollectionStudy): string {
  const p = study.holdout_progress;
  if (!study.consent) return "Wait for the Owner to publish the consent.";
  if (!study.can_manage) return study.memberships.some(m => m.role === "custodian" && !m.active)
    ? "You have withdrawn as custodian. The Owner must start a new study with another custodian."
    : "Read the consent below and accept it as custodian. The Owner can then open collection.";
  if (p?.seal_broken) return "The seal is no longer valid because some of its data is no longer available. Do not evaluate it. It cannot be resealed; start a new study if you need a replacement.";
  if (study.status === "SEALED") {
    if (p?.evaluation.stage === "registered" && p.evaluation.available) return "Next: approve the evaluation below after the operator checks technical readiness.";
    if (canRenewEvaluation(study)) return "The approval expired. Review consent and independence again before renewing it below.";
    if (p?.evaluation.stage === "completed") return "The evaluation is finished. Its aggregate report is in the study audit below.";
    return "This holdout is sealed. Keep a copy of the seal below outside this server.";
  }
  if (study.status === "CLOSED") return targetReached(study)
    ? "Review the repeat-check quality, then seal the holdout. Sealing is permanent."
    : "Collection is closed below its target. Ask the Owner to reopen it.";
  if (canRegisterPlan(study)) return "Next: register the evaluation plan below. This must happen before the first portrait is uploaded.";
  if (study.status !== "OPEN") return "Wait for the Owner to open collection.";
  if (p?.members_waiting) return "Next: verify the participants who are waiting.";
  if (p?.portraits_waiting) return "Next: review the portraits that are waiting.";
  return targetReached(study) ? "The target is reached. Ask the Owner to close collection."
    : "Nothing is waiting for you. More participants or ratings are needed to reach the target.";
}

/** The plan is fixed before any portrait exists; the server also checks deleted uploads. */
export function canRegisterPlan(study: CollectionStudy): boolean {
  const p = study.holdout_progress;
  return study.can_manage && !!p && p.evaluation.available && p.evaluation.stage === "none"
    && ["DRAFT", "PAUSED", "OPEN"].includes(study.status) && study.photo_count === 0;
}

function canCommitApproval(study: CollectionStudy, stage: "registered" | "expired"): boolean {
  const p = study.holdout_progress;
  return study.can_manage && study.status === "SEALED" && !!study.seal_sha256 && !!study.consent && !!p
    && !p.seal_broken && p.evaluation.available && p.evaluation.stage === stage;
}

export function canApproveEvaluation(study: CollectionStudy): boolean {
  return canCommitApproval(study, "registered");
}

export function canRenewEvaluation(study: CollectionStudy): boolean {
  return canCommitApproval(study, "expired");
}

/** Where the evaluation stands. Never a result. */
export function evaluationStatus(study: CollectionStudy): string {
  const p = study.holdout_progress;
  const stage = p?.evaluation.stage;
  if (stage === "completed") return "The one evaluation of this holdout is finished.";
  if (stage === "started") return "An evaluation has started. If it stopped early, it cannot be repeated on this holdout.";
  if (stage === "expired") return "The custody approval has expired.";
  if (stage === "approved") return p?.evaluation.previous_approval_id
    ? "The custodian renewed approval for the same evaluation."
    : "The custodian has approved one evaluation.";
  if (stage === "registered") return "The evaluation plan is registered and cannot be changed.";
  if (!p?.evaluation.available) return "This server cannot record an evaluation plan for this study. A fixture rehearsal can continue, but it cannot be evaluated here.";
  return study.photo_count > 0 || !["DRAFT", "PAUSED", "OPEN"].includes(study.status)
    ? "No evaluation plan was registered before the first portrait, so this holdout can never be evaluated."
    : "No evaluation plan is registered yet.";
}

export function targetReached(study: CollectionStudy): boolean {
  const p = study.holdout_progress;
  return !!p && p.subjects_complete >= p.target_subjects;
}

/** The server enforces the same rule; fixtures may seal small rehearsals. */
export function canSeal(study: CollectionStudy): boolean {
  const p = study.holdout_progress;
  return study.can_manage && study.status === "CLOSED" && !!p && !p.seal_broken
    && p.portraits_complete > 0 && (study.fixture_only || targetReached(study));
}
