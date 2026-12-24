import {z} from "zod";
import type {CollectionStudy, StudyAIAnnotation, StudyAIImportResult, StudyAssignment, StudyExport, StudyExternalImportPreflight, StudyExternalImportResult, StudyExternalHumanImportResult, StudyPhoto} from "@auvylen/contracts";
export const studiesPath = "/research/studies";
const member = z.object({id: z.uuid(), role: z.string(), approved: z.boolean(), active: z.boolean(), consent_current: z.boolean().default(true), verification_reference: z.string().nullable()});
export const studyPhotoSchema: z.ZodType<StudyPhoto> = z.object({id: z.uuid(), source_type: z.enum(["participant", "external_dataset"]).default("participant"), review: z.string(), pose: z.string(), lighting: z.string(), rating_count: z.number().int().nonnegative(), external_human_rating_count: z.number().int().nonnegative().default(0), ai_rating_count: z.number().int().nonnegative().default(0), member_id: z.uuid().nullable().default(null), created_at: z.string()});
const count = z.number().int().nonnegative();
const evaluationState = z.object({available: z.boolean(), stage: z.enum(["none", "registered", "approved", "expired", "started", "completed"]), plan_sha256: z.string().nullable(), candidate_manifest_sha256: z.string().nullable(), valid_until: z.string().nullable(), approval_id: z.uuid().nullable().default(null), previous_approval_id: z.uuid().nullable().default(null)});
const holdoutProgress = z.object({target_subjects: count, target_ratings: count, custodian_ready: z.boolean(), members_waiting: count, verified_contributors: count, verified_raters: count, portraits_waiting: count, portraits_approved: count, portraits_superseded: count, subjects_with_portrait: count, portraits_complete: count, subjects_complete: count, ratings_missing: count, seal_broken: z.boolean(), evaluation: evaluationState, earliest_expiry: z.string().nullable()});
export const studySchema: z.ZodType<CollectionStudy> = z.object({id: z.uuid(), title: z.string(), partition: z.enum(["development", "holdout"]), status: z.string(), fixture_only: z.boolean(), retention_days: z.number().int(), can_manage: z.boolean(), can_administer: z.boolean(), is_custodian: z.boolean().default(false), holdout_progress: holdoutProgress.nullable().default(null), consent: z.object({id: z.uuid(), version: z.number().int(), sha256: z.string(), text_en: z.string(), text_zh: z.string(), contact_en: z.string(), contact_zh: z.string(), rights_reference: z.string(), created_at: z.string()}).nullable(), memberships: z.array(member), members: z.array(member), photos: z.array(studyPhotoSchema), seal_sha256: z.string().nullable(), revision: z.number().int(), photo_count: z.number().int(), rating_count: z.number().int(), external_human_rating_count: z.number().int().nonnegative().default(0), ai_rating_count: z.number().int().nonnegative().default(0)});
export const studyAssignmentSchema: z.ZodType<StudyAssignment> = z.object({id: z.uuid(), expires_at: z.string(), not_before: z.string()});
export const studyExportSchema: z.ZodType<StudyExport> = z.object({id: z.uuid(), status: z.string(), sha256: z.string(), images: z.number().int(), subjects: z.number().int(), expires_at: z.string()});
export const studyStatusSchema = z.object({enabled: z.boolean(), ai_import_enabled: z.boolean().default(false), external_import_enabled: z.boolean().default(false), real_collection_enabled: z.boolean(), owner: z.boolean(), consumer_scoring_enabled: z.literal(false), export_min_raters: z.number().int().min(3)});
export const studyAIReference = /^[A-Za-z0-9][A-Za-z0-9_.\/:@-]{0,79}$/;
export const studyConsentDigest = /^[a-f0-9]{64}$/;
const provenance = z.string().trim().regex(studyAIReference);
export const studyAIFileSchema: z.ZodType<StudyAIAnnotation[]> = z.array(z.strictObject({
  photo_id: z.uuid(),
  rater_id: provenance,
  model_version: provenance,
  protocol_version: provenance,
  score: z.number().int().min(1).max(5),
})).min(1).max(250);
export const studyAIImportSchema: z.ZodType<StudyAIImportResult> = z.object({
  accepted: z.number().int().positive(),
  added: z.number().int().nonnegative(),
});
export const studyExternalImportSchema: z.ZodType<StudyExternalImportResult> = z.object({
  batch_id: z.uuid(), imported: z.number().int().nonnegative(),
  existing: z.number().int().nonnegative(), rejected: z.number().int().nonnegative(),
  rows: z.array(z.object({
    filename: z.string(), status: z.enum(["imported", "existing", "rejected"]),
    photo_id: z.uuid().nullable(), reason: z.string().nullable(),
  })),
});
export const studyExternalPreflightSchema: z.ZodType<StudyExternalImportPreflight> = z.object({
  ready: z.literal(true), max_request_bytes: z.number().int().positive(), max_files: z.number().int().positive(),
});
export const studyExternalHumanImportSchema: z.ZodType<StudyExternalHumanImportResult> = z.object({
  imported: z.number().int().nonnegative(), updated: z.number().int().nonnegative(),
  rejected: z.number().int().nonnegative(),
  rejections: z.array(z.object({row: z.number().int().positive(), reason: z.string()})),
});
export const studySavedSchema = z.object({saved: z.literal(true)});
export const studyErrors: Record<string, string> = {
  study_disabled: "Research collection is disabled. No participant data can be collected.",
  study_fixture_only: "This environment accepts authorized test fixtures only. Do not submit a real participant portrait.",
  study_real_paused: "Real collection is paused. Withdrawal is still available.",
  study_not_found: "This study item is unavailable or you do not have access.",
  study_custody_required: "This action requires the study's independent custodian. Owner privileges do not unlock holdout data.",
  study_custodian_required: "Choose an independent custodian account and ask them to accept the study consent before opening.",
  study_evaluation_plan_required: "Register the evaluation plan first. A real holdout without one can never be evaluated.",
  study_holdout_too_large: "This holdout has more portraits than the evaluator accepts, and sealing is permanent. Remove some portraits first.",
  holdout_plan_must_precede_photos: "The evaluation plan must be registered before the first portrait is uploaded.",
  holdout_evaluation_unavailable: "Evaluation is not available for this study on this server.",
  holdout_fixture_evaluation_local_only: "Test-fixture holdouts can only be evaluated in a development or test environment.",
  holdout_real_evaluation_disabled: "Real holdout evaluation is switched off on this server. The operator must complete its separate review first.",
  holdout_evaluation_already_committed: "This is already registered or approved, and it cannot be changed.",
  holdout_evaluation_conflict: "The evaluation records conflict. Stop, and ask the operator to investigate.",
  holdout_evaluation_not_committed: "The holdout must be sealed, with the plan registered beforehand, before an evaluation can be approved.",
  holdout_evaluation_expiry_or_size: "The approval was refused. It may last at most 24 hours, must end before the first portrait is deleted, and needs enough people in the holdout.",
  holdout_evaluation_attempted: "This holdout has already been used for an evaluation attempt. Approval cannot be renewed.",
  holdout_evaluation_approval_mismatch: "Renewal requires an existing approval with the same pinned plan, candidate, seal and consent.",
  holdout_evaluation_approval_still_valid: "The current approval is still valid. Refresh before trying again.",
  holdout_evaluation_seal_or_retention_changed: "The holdout changed or the requested approval would outlast its remaining portrait retention.",
  holdout_review_reference_invalid: "Enter genuine review references without brackets or placeholders.",
  study_custodian_role: "The custodian verifies participants, so this account cannot also contribute or rate in this study.",
  study_independence_required: "Confirm that you have no part in any earlier Auvylen study before joining this independent holdout.",
  study_holdout_incomplete: "This holdout has not reached its target yet. Sealing is permanent, so ask the Owner to reopen collection instead.",
  study_partition_locked: "This account already belongs to the other research partition. People cannot move between development and holdout studies.",
  study_member_approval_required: "Staff must verify your study participation before you can upload or rate.",
  study_consent_required: "Publish and read a consent version before opening this study.",
  study_consent_changed: "The consent version changed. Read the latest version and consent again before continuing.",
  study_closed: "This study is not collecting now. Your withdrawal controls remain available.",
  study_sealed: "This holdout is frozen. Collection cannot resume or be silently redefined.",
  study_seal_requires_closed_holdout: "Only the independent custodian can seal a closed holdout study.",
  study_invite_invalid: "This private invitation is invalid, rotated or no longer accepting participants.",
  study_invite_already_issued: "That invitation was already issued. Rotate it to create a new code.",
  study_withdrawn: "You have withdrawn from this study. Your images and ratings cannot be reactivated.",
  study_fresh_signin: "A recent sign-in is required for study administration. Sign in again and retry.",
  study_request_conflict: "This request conflicts with a previous action. Refresh the study and try again.",
  study_duplicate_image: "This photograph is already present. Duplicate pictures cannot add independent evidence.",
  study_duplicate_person: "The verification reference is already linked to another person or differs from this person's existing reference.",
  study_image_format: "Choose a JPEG or PNG image.",
  study_image_size: "Use a JPEG or PNG up to 4 MiB and 4096 pixels, with a shorter side of at least 224 pixels.",
  study_upload_attestation: "Confirm that this is your own authorized adult portrait and complete the capture details.",
  study_image_integrity: "The private image failed integrity verification. Contact the study operator.",
  study_assignment_expired: "This assignment expired or is no longer eligible. Request the next portrait.",
  study_rating_required: "Choose one rating from 1 to 5, or skip the portrait.",
  study_too_fast: "View the portrait for at least two seconds before saving your rating.",
  study_busy: "Image processing is busy. Wait a moment and retry the same request.",
  study_limit: "The study resource limit has been reached. Contact the operator.",
  study_holdout_not_exportable: "Independent holdout images and labels cannot enter a development export.",
  study_export_close_first: "Close the development study before creating a stable export.",
  study_no_eligible_data: "No approved portrait has enough independent eligible ratings yet.",
  study_export_revoked: "This export expired or was revoked. Downloaded copies must not be used.",
  study_export_integrity: "The export failed integrity verification.",
  study_export_limit: "The export exceeds the 64 MiB safety limit. Use a smaller approved study.",
  study_export_scale_mismatch: "Some saved ratings are outside the 1–5 scale. Start a new study; old ratings are never rescaled.",
  study_consent_placeholders: "Replace every [bracketed] item in the consent and contact text before publishing a real study.",
  study_external_disabled: "External portrait import is disabled.",
  study_external_unavailable: "Select an open, paused, or closed development study.",
  study_external_payload: "Choose a ZIP or JPG files and a CSV or JSON manifest.",
  study_external_size: "The external portrait batch exceeds 200 MiB.",
  study_external_disconnected: "The upload stopped before the server received the whole batch. Nothing was imported. Refresh study counts before retrying.",
  study_external_review: "Confirm the research rights and enter a private review reference.",
  study_external_no_export_data: "There are no eligible external portraits in this study.",
  study_ai_external_rights_required: "Enter the reviewed external rights hashes from the inventory.",
  study_external_human_payload: "Use a JSON array of 1–500 ratings and complete both attestations.",
  study_external_human_size: "The external human rating batch exceeds 256 KiB.",
  study_ai_disabled: "AI score upload is disabled.",
  study_ai_unavailable: "Open the development study before importing AI scores.",
  study_ai_invalid_payload: "Use the AI score JSON format shown in the portal.",
  study_ai_payload_size: "The AI score batch exceeds 192 KiB. Split it into smaller files.",
  study_ai_duplicate_row: "A photo and AI rater ID appear together more than once in this batch.",
  study_ai_photo_unavailable: "A photo is unavailable or ineligible. Download the current photo inventory and check its study and ID.",
  study_ai_consent_required: "A reviewed consent hash is missing. Check the consent version recorded for each submitted photo.",
  study_ai_rating_conflict: "An AI rating already exists with different data for this photo and rater ID.",
  study_ai_no_export_data: "There are no AI scores for the portraits eligible for this export.",
};
