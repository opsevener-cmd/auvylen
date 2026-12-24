# V2 sealed holdout: aggregate-only rehearsal

**Status: development/fixture evaluation only. Do not recruit on the strength of this
change.** The initial independent experiment is 30 distinct adult contributors
(one portrait each), at least five independently verified primary ratings per
portrait, and independent custody. This is not S1 (200 independent people and at
least 30 independent raters per portrait), not a commercial authorization, and not
a release threshold. No consumer model flag is changed.

## Rehearse before opening a real collection

In an isolated development/test environment, with no customer database, private
production volumes or production credentials:

```sh
uv sync --locked
uv run pytest services/api/tests/test_holdout_evaluation.py -q
uv run ruff check .
uv run ruff format --check .
uv run mypy
```

The test creates generated RGB images and fixture-only accounts, five fake
contributors, three fixture raters and a mathematical ridge candidate. It goes
through consent, verification, upload, approval, close, seal and custody approval.
The 15 fake scores are seeded in the test database to test the aggregate evaluator
without assignment timing. It checks technical readiness before approval, expiry and
renewal, authorized preflight, one-shot prediction, aggregate retrieval and withdrawal.
It does not test actual human accuracy,
independence of real people, DINOv2 performance on the VPS, or the full collection UI.
The collection routes and pages, including assignments, expiry, withdrawal and access
restrictions, are rehearsed separately in `test_holdout_rehearsal.py` and the study browser test. Do not reuse
production credentials, volunteers or pictures in either rehearsal.

## Before any real recruitment (still blocked)

1. Review and integrate the collection and evaluation PRs; exercise the complete
   fixture workflow in a clean isolated environment. Check actual DINOv2 artifact
   readiness and resource limits separately using generated inputs.
2. Independently verify the real development candidate's permissions and provenance,
   freeze one **1–5 DINOv2 native ridge** checkpoint and its manifest digest, freeze
   the training-only mean and median, and verify the development collection digest
   and complete development-photo fingerprint inventory. No holdout data may enter
   training, tuning, calibration, the baselines or model selection. This change
   does not create an actual development candidate or verify permission originals.
3. Independent custodian reviews the plan, holds a genuine consent/independence
   evidence record locally, and verifies that training subjects, contributors and
   raters are independent under the agreed protocol. The software checks recorded
   identity partitions, receipts, verification references, distinct IDs and exact
   hashes; it cannot itself verify a paper consent, human identity, or a visually
   modified duplicate of a photograph.
4. Only once that rehearsal, candidate preparation, separate operator review and
   custody are complete, consider enabling the separate **private evaluation** gate,
   and preregister **before the first upload**. In production, the default remains:

```dotenv
STUDY_HOLDOUT_REAL_EVALUATION_ENABLED=false
STUDY_HOLDOUT_EVALUATION_REVIEW_REFERENCE=
```

   A real evaluation requires the existing real collection setting and review as
   well as the separate review reference; neither approves release. Synthetic
   evaluation runs only in `development` or `test`. No changes to photo retention.
5. Only then recruit. Plan for evaluation immediately after sealing and before the
   earliest individual photo expires; do not assume sealing renews 90 days. Urgent
   expiry/withdrawal invalidates the seal rather than bypassing consent.

## Operator interface

The private plan is a JSON object validated by `holdout_evaluation.Plan` (format
`auvylen-holdout-aggregate-v1`); see that model for all required fields. The
development-photo fingerprint list must cover normalized pixel hashes, stored byte
hashes and decoded-image digests of the reviewed corresponding development material.
The custodian verifies the list, training-only baseline values and references before
pinning. A fingerprint list is sensitive; keep the plan private and out of Git and CI.
Exact SHA-256 of the JSON file bytes is the plan pin. The exact pinned candidate
manifest must predate plan registration. Store the immutable candidate in the private
model volume (not the web/proxy containers).

The custodian normally uses the **Sealed evaluation** section of the study page, which calls
the two routes below. Collection enforces the same limits as the evaluator: see the
[campaign runbook](holdout-campaign.md) and the [rehearsal report](holdout-rehearsal-report.md).

Use the signed-in **designated custodian** account (not Owner), fresh authentication
and the existing CSRF/Origin mechanism to call these authenticated JSON routes.
These routes only accept custody commitments, never images/labels:

* `POST /api/v1/research/studies/{study_id}/holdout-evaluation/plan`:
  `idempotency_key` (UUID), `plan_sha256`, `candidate_manifest_sha256`.
  Register once before initial upload; there is no replacement model.
* After normal close and seal, `POST /api/v1/research/studies/{study_id}/holdout-evaluation/approve`:
  the same pins, a new `idempotency_key`, exact `seal_sha256`, current
  `consent_sha256`, `consent_review_reference`, `independence_review_reference`,
  `valid_until` (timezone-aware ISO timestamp, no more than 24 hours ahead and
  no later than earliest photo expiry), `reviewed_evaluation_only: true`.
  Approve when the private operator has completed technical readiness and is prepared
  to perform the evaluation. Use genuine consent and independence evidence.
* `POST /api/v1/research/studies/{study_id}/holdout-evaluation/renew`: after approval
  expires, send the same request schema with a new idempotency key, fresh review
  references and a new expiry. The plan, candidate manifest, seal and consent pins
  must all match the expired approval. The custodian must sign in freshly and
  reaffirm evaluation-only use. Renewal checks the live seal and the remaining
  retention window. It appends an audit row referencing the previous approval.
  Retrying the same request while that renewal is current does not create another
  row. An evaluation claim, including one that failed before producing a report,
  prevents renewal.

The CLI runs within the isolated research environment. Before requesting custody
approval, check the plan pin, candidate and extractor runtime using a generated
image. Technical readiness works without a database connection, a holdout seal
or an approval. It returns a status and the candidate pin. The generated score
is discarded. A successful check does not establish that the real holdout is
eligible, that the plan was registered in time, or that evaluation is authorized.

```sh
python -m aevyra_api.studies.holdout_evaluation \
  --mode fixture --plan-sha256 "$PLAN_SHA256" \
  --candidate-dir "$PRIVATE_CANDIDATE_DIR" --readiness-only < "$PRIVATE_PLAN"
```

Use fixture mode for the generated fixture candidate. In real mode, technical
readiness instead checks the pinned non-fixture DINOv2 candidate on the same
generated pixels and can run while the real evaluation gate is off.

After custody approval, run authorized preflight with the exact plan and seal
pins. Unlike technical readiness, preflight checks live holdout records and
private artifact bytes. For a generated fixture session:

```sh
python -m aevyra_api.studies.holdout_evaluation \
  --mode fixture --plan-sha256 "$PLAN_SHA256" --seal-sha256 "$SEAL_SHA256" \
  --candidate-dir "$PRIVATE_CANDIDATE_DIR" --preflight-only < "$PRIVATE_PLAN"
```

After preflight, remove `--preflight-only` for the single aggregate evaluation.
The real mode is separately disabled by default. Never switch modes to defeat a
refusal.

The preflight checks exact current seal, permission/partition/receipt records,
candidate pin, extractor availability, expiry, bytes and duplicate fingerprints.
It does not run predictions, create exports or claim an evaluation attempt.
The evaluation claims a one-shot audit row, streams at most four portraits at once
and rechecks live custody and seal before each batch and after inference. Only
aggregate metrics, counts and pins are returned/stored in the private audit:
MAE, RMSE, Spearman, subject-macro MAE, development-only mean and median baselines.
No individual predictions, labels, identifiers, embeddings, image exports,
checkpoints or release verdicts. Spearman can be null for constant scores.
A completed, unchanged seal can return the original aggregate, not rerun the model.
Failure after the attempt is claimed is fail-closed; no second attempt or parameter
shopping on that holdout. Withdrawal/expiry disables further retrieval from the
evaluator, including if it occurs during inference; a previously received aggregate
cannot be recalled. The operator has privileged host access, so custody also requires
operational restrictions and an independent review of execution/outputs.

The output always has `release_eligible: false`, `commercial_clearance: false`,
and `consumer_enabled: false`; the S1 sample-floor indicator alone is explicitly
not a release gate. A separate model-release review and owner decision remain
required. Renewing approval extends only the authorization window for an unattempted,
unchanged seal. It cannot extend photo retention, restore a withdrawn record, or
make an invalidated seal usable.
