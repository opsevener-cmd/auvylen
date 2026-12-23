import type {CollectionStudy} from "@auvylen/contracts";

/** What the Owner should do next in a holdout. The Owner never verifies people or portraits here. */
export function ownerHoldoutNext(study: CollectionStudy): string {
  const p = study.holdout_progress;
  if (!study.consent) return "Next: publish the consent (open “Publish a new consent version” below).";
  if (p?.seal_broken) return "The seal is no longer valid because data was removed. This holdout cannot be resealed; start a new study if you need a replacement.";
  if (study.status === "SEALED") return "This holdout is sealed. Keep a copy of the seal below outside this server.";
  if (study.status === "CLOSED") return targetReached(study)
    ? "Collection is closed. The custodian now seals the holdout."
    : "Collection is closed below its target. Reopen collection, or leave it unsealed.";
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
  if (p?.seal_broken) return "The seal is no longer valid because data was removed. This holdout cannot be resealed; start a new study if you need a replacement.";
  if (study.status === "SEALED") return "This holdout is sealed. Keep a copy of the seal below outside this server.";
  if (study.status === "CLOSED") return targetReached(study)
    ? "Review the repeat-check quality, then seal the holdout. Sealing is permanent."
    : "Collection is closed below its target. Ask the Owner to reopen it.";
  if (study.status !== "OPEN") return "Wait for the Owner to open collection.";
  if (p?.members_waiting) return "Next: verify the participants who are waiting.";
  if (p?.portraits_waiting) return "Next: review the portraits that are waiting.";
  return targetReached(study) ? "The target is reached. Ask the Owner to close collection."
    : "Nothing is waiting for you. More participants or ratings are needed to reach the target.";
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
