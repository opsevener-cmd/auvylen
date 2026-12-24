/** Wire contract for GET /ready; validated at the frontend network boundary. */
export type DependencyStatus = "ok" | "unavailable";
export interface ReadinessResponse {
  status: "ready" | "not_ready";
  dependencies: { database: DependencyStatus; redis: DependencyStatus };
}

export type OrderStatus = "CREATED" | "PENDING_PAYMENT" | "PAID" | "FULFILLING" | "COMPLETED" | "FAILED" | "CANCELLED" | "REFUNDED";
export interface Product {
  id: string; slug: string; name: string; description: string; product_type: string;
  price_amount: number; currency: string; active: boolean;
}
export interface Order {
  public_order_id: string; product: Product; provider: string; amount: number;
  currency: string; status: OrderStatus; created_at: string; paid_at: string | null;
  completed_at: string | null; analysis_id: string | null;
}
export interface Payment {
  payment_id: string; provider: string; status: "PENDING" | "SUCCEEDED" | "FAILED" | "REFUNDED";
  amount: number; currency: string;
}
export interface Analysis {
  id: string; scoring_engine_slug: string; status: "CREATED" | "PROCESSING" | "COMPLETED" | "FAILED";
  created_at: string; started_at: string | null; completed_at: string | null; failure_reason: string | null;
}
export interface AnalysisResult {
  analysis_id: string; raw_score: number; display_score: number; engine_slug: string;
  engine_version: string; calibration_version: string | null; created_at: string;
  metadata: {synthetic: true; scored_at: string; [key: string]: unknown};
}
export interface AccountUser {public_user_id: string; login_identifier: string; role: "user" | "owner"}
export interface CreditEntry {id: string; amount: number; transaction_type: string; balance_after: number; created_at: string}
export interface Account {user: AccountUser; wallet: {balance: number; transactions: CreditEntry[]}; analyses: Analysis[]}
export interface CreditProduct {slug: string; name: string; credit_cost: number; available: boolean}
export interface RedemptionResult {credits_added: number; balance: number}
/** Stripe Checkout Credit packs (test mode only until the owner approves live keys). */
export interface CreditPack {slug: string; name: string; credits: number; price_amount: number; currency: string}
export interface CreditCheckoutRequest {pack_slug: string}
export interface CreditCheckout {public_purchase_id: string; checkout_url: string}
export interface CreditPurchase {
  public_purchase_id: string;
  status: "CREATED" | "PENDING" | "PAID" | "EXPIRED" | "FAILED";
  credits: number; price_amount: number; currency: string;
  created_at: string; paid_at: string | null;
}
/** Self-service erasure. Uploaded photos are kept unless delete_photos is true. */
export interface AccountDeleteRequest {password: string; confirmation: "DELETE"; delete_photos: boolean}
export interface AccountDeleteResult {erased: true; photos_deleted: boolean}
export interface ResearchJob {
  progress: number; phase: string; payload: Record<string, unknown> | null;
  id: string;
  provider: string;
  kind: string;
  status: "QUEUED" | "RUNNING" | "COMPLETED" | "FAILED";
  result: Record<string, unknown> | null;
  failure_reason: string | null;
  created_at: string;
  completed_at: string | null;
}

export interface ResearchStatus {
  enabled: boolean;
  authorized: boolean;
  synthetic_available: boolean;
  providers: {slug: string; display_name: string; available: boolean; reason: string}[];
}

export interface PreferenceProject {id: string; name: string; created_at: string}
export interface PreferenceDataset extends PreferenceProject {
  project_id: string; source: string; source_url: string; license: string;
  rating_min: number; rating_max: number; archived: boolean; expires_at: string;
  image_count: number; rated_count: number; compared_count: number;
  /** Included in image_count and the storage quota; never rated, compared or trained on. */
  prediction_count: number;
}
/** Percent-encoded JSON in X-Upload-Metadata for JPEG/PNG binary uploads. */
export interface ImageUploadMetadata {
  adult_authorized_consent: true; subject_group: string | null;
  /** "prediction" photographs are never rated, compared or included in training snapshots. */
  purpose?: "annotation" | "prediction";
}
export interface PreferenceImage {
  id: string; dataset_id: string; width: number; height: number;
  subject_group: string | null; excluded: boolean; created_at: string;
  score: number | null; rating_recorded: boolean; purpose: "annotation" | "prediction";
}
export interface PreferencePair {
  id: string; left_id: string; right_id: string;
  choice: "left" | "right" | "equal" | "skip"; updated_at: string;
}
export interface PreferenceDetail {
  dataset: PreferenceDataset; images: PreferenceImage[]; pairs: PreferencePair[];
}

export interface PersonalModel {
  id: string; dataset_id: string | null; project_id: string; version: number;
  state: "TRAINING" | "READY" | "FAILED" | "ARCHIVED" | "DELETED";
  training_job_id: string; extractor: string; implementation: string;
  configuration: Record<string, unknown>; metrics: Record<string, unknown> | null;
  limitations: string[]; created_at: string; completed_at: string | null; expires_at: string;
}

export interface EngineMetadata {
  slug: string; display_name: string; version: string; licensing_status: string;
  provenance: string; commercial_allowed: boolean; research_allowed: boolean;
  production_enabled: boolean; synthetic: boolean;
}

export interface FeatureExtractor {
  id: string; available: boolean; reason: string; manifest: Record<string, unknown>;
}

export type AdminValue = string | number | boolean | null | AdminValue[] | {[key: string]: AdminValue};
export interface AdminPage {items: Record<string, AdminValue>[]; total: number; page: number; page_size: number}
export interface AdminResult {data: Record<string, AdminValue>}
export interface OwnerOverview {
  counts: Record<string, number>; jobs: Record<string, number>; credits: Record<string, number>;
  health: Record<string, AdminValue>; providers: Record<string, AdminValue>[];
  extractors: Record<string, AdminValue>[]; usage: Record<string, AdminValue>[]; quotas: Record<string, number>;
  environment: string; research_enabled: boolean; free_product_access: true;
}

/** Phase 6 aesthetic model. Percent-encoded JSON in X-Upload-Metadata; attestations, not inference. */
export interface AestheticUploadMetadata {
  idempotency_key: string; adult_subject_attested: true; single_subject_attested: true; authorized_consent: true;
}
export interface AestheticModelCard {
  model_version: string; calibration_version: string; implementation: string; extractor: string;
  dataset_name: string; dataset_license: string; annotator_population: string; synthetic: boolean;
  test_images: number; test_subjects: number; test_mae: number; mean_baseline_mae: number;
  test_spearman: number | null; test_distribution_loss: number; mean_distribution_baseline_loss: number;
  interval_level: number; interval_half_width: number | null; interval_test_coverage: number | null;
}
export interface AestheticStatus {
  enabled: boolean; authorized: boolean; available: boolean; reason: string;
  model: AestheticModelCard | null; limitations: string[];
}
export interface AestheticResult {
  raw_score: number; display_score: number; engine: string; version: string; calibration_version: string;
  timestamp: string; synthetic: boolean; score_10: number; expected_rating_5: number;
  rating_distribution: number[]; rating_spread_10: number; interval_level: number;
  interval_low: number | null; interval_high: number | null; extractor: string; processing_duration_ms: number;
  adult_basis: "user_attestation"; single_subject_basis: "user_attestation"; automated_face_detection: "not_implemented";
}
export interface AestheticAnalysis {
  id: string; status: "QUEUED" | "RUNNING" | "COMPLETED" | "FAILED"; progress: number; phase: string;
  failure_reason: string | null; model_version: string; image_retained: boolean;
  result: AestheticResult | null; created_at: string; completed_at: string | null;
}

export type ReadinessReason = "archived" | "too_few_ratings" | "too_few_groups" | "insufficient_split" | "no_score_variation" | "too_many_ratings";
/** Server-side training eligibility, computed with the same checks as a training request. */
export interface TrainingReadiness {
  eligible: boolean; reasons: ReadinessReason[]; rated: number; required_ratings: number;
  groups: number; required_groups: number; awaiting: number; skipped: number; excluded: number; prediction_only: number;
}

/** Phase 7A consented collection: no consumer model output and no holdout exports. */
export interface StudyConsent {id: string; version: number; sha256: string; text_en: string; text_zh: string; contact_en: string; contact_zh: string; rights_reference: string; created_at: string}
export interface StudyMember {id: string; role: string; approved: boolean; active: boolean; consent_current?: boolean; verification_reference: string | null}
export interface StudyPhoto {source_type?: "participant" | "external_dataset"; id: string; review: string; pose: string; lighting: string; rating_count: number; external_human_rating_count?: number; ai_rating_count?: number; member_id?: string | null; created_at: string}
/** Commitment stage and pins only; never a result. */
export interface HoldoutEvaluationState {available: boolean; stage: "none" | "registered" | "approved" | "expired" | "started" | "completed"; plan_sha256: string | null; candidate_manifest_sha256: string | null; valid_until: string | null; approval_id: string | null; previous_approval_id: string | null}
/** Counts only: no scores, distributions, identities or photo IDs. */
export interface HoldoutProgress {target_subjects: number; target_ratings: number; custodian_ready: boolean; members_waiting: number; verified_contributors: number; verified_raters: number; portraits_waiting: number; portraits_approved: number; portraits_superseded: number; subjects_with_portrait: number; portraits_complete: number; subjects_complete: number; ratings_missing: number; seal_broken: boolean; evaluation: HoldoutEvaluationState; earliest_expiry: string | null}
export interface CollectionStudy {id: string; title: string; partition: "development" | "holdout"; status: string; fixture_only: boolean; retention_days: number; can_manage: boolean; can_administer: boolean; is_custodian?: boolean; holdout_progress?: HoldoutProgress | null; consent: StudyConsent | null; memberships: StudyMember[]; members: StudyMember[]; photos: StudyPhoto[]; seal_sha256: string | null; revision: number; photo_count: number; rating_count: number; external_human_rating_count?: number; ai_rating_count?: number}
export interface StudyAssignment {id: string; expires_at: string; not_before: string}
export interface StudyExport {id: string; status: string; sha256: string; images: number; subjects: number; expires_at: string}

export interface StudyExportRequest {idempotency_key: string; include_adjusted?: boolean; include_ai?: boolean; include_external?: boolean; include_external_human?: boolean}
export interface StudyAIAnnotation {photo_id: string; rater_id: string; model_version: string; protocol_version: string; score: number}
export interface StudyAIImport {idempotency_key: string; annotations: StudyAIAnnotation[]; reviewed_consent_sha256: string[]; reviewed_external_rights_sha256?: string[]; review_reference: string; rights_confirmed: true}
export interface StudyAIImportResult {accepted: number; added: number}
export interface StudyExternalImportRow {filename: string; status: "imported" | "existing" | "rejected"; photo_id: string | null; reason: string | null}
export interface StudyExternalImportResult {batch_id: string; imported: number; existing: number; rejected: number; rows: StudyExternalImportRow[]}
/** Server checks for an external import passed; the client sends the large upload only after this. */
export interface StudyExternalImportPreflight {ready: true; max_request_bytes: number; max_files: number}

/** Photo check: photo technique plus constructive appearance feedback (owner decision 2026-11-25). */
export type PhotoCheckAvailability = "ready" | "disabled" | "not_configured" | "paid_tier_unconfirmed" | "paused";
/** Neutral on purpose: "cannot_analyse" covers more than one person, a possible minor and explicit content. */
export type PhotoCheckRefusal = "no_person" | "not_a_photo" | "cannot_analyse";
export type PhotoCheckRoastLevel = "off" | "gentle" | "spicy";
export type PhotoCheckFunding = "free_signup" | "free_weekly" | "credits" | "owner";
export type PhotoCheckBand = 1 | 2 | 3 | 4;
export type PhotoCheckArchetype = "hk_film_lead_90s" | "indie_band_frontman" | "old_money_weekend" | "city_pop_album_cover" |
  "film_camera_diary" | "campus_drama_lead" | "street_style_snap" | "art_house_poster" | "sunday_brunch_regular" |
  "startup_keynote" | "travel_vlogger" | "late_night_jazz_bar";
export interface PhotoCheckStatus {
  available: boolean; reason: PhotoCheckAvailability; consent_version: string; consent_required: boolean;
  free_checks_now: number; free_signup_remaining: number; next_free_on: string | null;
  credit_cost: number; credit_balance: number; roast_available: boolean; max_photos: number;
}
export interface PhotoCheckConsentRequest {consent_version: "gemini-paid-v2"; adult_confirmed: true; processing_accepted: true}
export interface PhotoCheckRequest {photos: string[]; language: "en" | "zh-CN"; self_and_adult_confirmed: true; roast: PhotoCheckRoastLevel}
export interface PhotoScores {lighting: number; sharpness: number; framing: number; expression: number; eye_contact: number; background: number}
export interface PhotoAppearance {strengths: string[]; flattering: string[]; tips: string[]; band: PhotoCheckBand}
export interface PhotoRoast {lines: string[]; vibe: PhotoCheckArchetype | null}
export interface PhotoCheckPhoto {
  index: number; rank: number | null; usable: boolean; refusal_reason: PhotoCheckRefusal | null;
  scores: PhotoScores | null; raw_score: number | null; display_score: number | null; tips: string[];
  /** Stage 1 gate: true when usable and raw_score >= 6.0. Only then are appearance and roast present. */
  quality_passed: boolean;
  native_score?: {version: string; score: number};
  appearance: PhotoAppearance | null; roast: PhotoRoast | null;
}
export interface PhotoCheckResult {
  id: string; photos: PhotoCheckPhoto[]; engine: string; model: string;
  /** True when the advanced model served this check (Credits or Owner). */
  advanced: boolean; prompt_version: string;
  created_at: string; funding: PhotoCheckFunding; credits_charged: number; free_checks_now: number; next_free_on: string | null;
}

export type PhotoModelAvailability = PhotoCheckAvailability | "safeguards_pending" | "not_installed" | "not_approved";
/** One entrance on the photo check page. */
export interface PhotoModel {slug: string; kind: "hosted" | "native"; version: string; available: boolean; reason: PhotoModelAvailability; consent_version: string; consent_required: boolean; scale: [number, number] | null}
export type NativeRefusal = PhotoCheckRefusal | "too_small" | "too_dark" | "too_bright" | "blurry";
export interface NativeConsentRequest {consent_version: "auvylen-native-v1"; adult_confirmed: true; processing_accepted: true}
export interface NativeCheckRequest {photos: string[]; self_and_adult_confirmed: true}
export interface NativeCheckPhoto {index: number; refusal_reason: NativeRefusal | null; score: number | null; raw_score: number | null}
export interface NativeCheckResult {model: string; version: string; scale: [number, number]; created_at: string; photos: NativeCheckPhoto[]}

export interface StudyExternalHumanRating {photo_id: string; rater_code: string; score: number; scale: string}
export interface StudyExternalHumanImport {idempotency_key: string; ratings: unknown[]; review_reference: string; rights_confirmed: true; independent_adult_humans_confirmed: true}
export interface StudyExternalHumanImportResult {imported: number; updated: number; rejected: number; rejections: {row: number; reason: string}[]}

/** Custodian-only immutable holdout evaluation commitments (no labels or portraits). */
export interface HoldoutPlanPin {
  idempotency_key: string; plan_sha256: string; candidate_manifest_sha256: string;
}
export interface HoldoutApproval extends HoldoutPlanPin {
  seal_sha256: string; consent_sha256: string; consent_review_reference: string;
  independence_review_reference: string; valid_until: string; reviewed_evaluation_only: true;
}
