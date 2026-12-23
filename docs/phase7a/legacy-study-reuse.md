# Legacy study reuse: operator preflight

The original fixture study is **not** converted to a commercial study. Its consent,
receipts, portraits, scores, retention and exports remain unchanged. Existing
approvals are useful for inventory, not proof of new-purpose consent. Old trained
weights are not cleared by this procedure.

## Run a read-only inventory

From the VPS checkout, after reviewing the script (no rebuild or migration is needed
if the existing API image has the current collection tables):

```sh
cd /opt/auvylen-b
dc() { docker compose --env-file .env.production -p auvylen-b -f docker-compose.prod.yml --profile research "$@"; }
dc exec -T api python -c "$(cat services/api/src/aevyra_api/studies/migration_preflight.py)" --source-title Test1
```

With an independently authorized real development study that is OPEN or PAUSED,
add `--target-title 'Exact target title'`. Titles must match only one study.
The command uses one read-only repeatable-read PostgreSQL transaction and outputs
aggregate counts, not IDs, references, consent text, filenames or image bytes.
It does not create an export or modify any row. Run through the trusted VPS
operator console, not an HTTP endpoint.

The source count includes existing participant photos with a stored artifact,
unexpired approval, verified active contributor and matching historical receipt.
Primary scores must be saved, non-repeat, on the current 1–5 scale, from distinct
verified active raters with a receipt; ratings from the recorded uploader are excluded. External
portraits, external human scores and AI scores cannot contribute. The configured
minimum distinct recorded rater count applies. The report uses
`contributor_accounts` (formerly misleadingly named `subjects`) for uploader
identities, not depicted people. `depicted_subject_identity_verified` is false:
these metadata checks cannot establish whether a rater is the depicted person. A target match additionally requires
the same account/role in the real study and a receipt for its current complete
consent version. Renewed consent versions invalidate old matches.

All counts are metadata-only candidates. They do not attest the existence or
hash of the underlying bytes, scope of consent, adult-verification documentation,
independence beyond recorded identity, or commercial permission. For the target,
an operator must review the actual consent language and evidence of permission
specifically covering reuse of the existing photos and scores for the intended
training and deployment. `commercial_clearance` is always false.

## Later work (not implemented)

- Provide a real-study reauthorization flow for existing contributors and raters,
  including previously collected media and ratings within an explicitly reviewed
  purpose, without changing historical receipts.
- Design source-to-target lineage, shared artifact reference handling, expiry and
  withdrawal propagation (including revocation of target exports and downstream
  training snapshots). Preserve subject grouping and holdout separation.
- Implement an authorized, idempotent, audited transactional reuse operation with
  integration tests for concurrent withdrawal and expired/rejected data.
- Use the existing export materialization and rights-review gates, train fresh
  weights on the cleared subset, evaluate independently, then request a separate
  release decision. Do not bypass the native-model registry or beta release gate.

## Private legacy roster for independently documented research permissions

When a contributor uploads portraits of several people, the contributor's
membership and receipt are not the depicted subjects' permission. They are
also not reliable subject grouping. The private roster is an operator
reconciliation step for already documented permissions, not a new receipt,
commercial consent grant, export or training authorization.

Generate a metadata-only draft for the eligible existing records. In the VPS
checkout, fetch and inspect the merged revision first, then run the script
with the existing API image (no rebuild or new database schema):

```sh
cd /opt/auvylen-b
dc() { docker compose --env-file .env.production -p auvylen-b -f docker-compose.prod.yml --profile research "$@"; }
umask 077
REVIEW_DIR="$(mktemp -d /root/auvylen-v2-review-XXXXXX)"
dc exec -T api python -c "$(cat services/api/src/aevyra_api/studies/migration_preflight.py)" \
  --source-title Test1 --draft-authorization > "$REVIEW_DIR/draft.json"
```

**Do not paste that file into chat, upload it to GitHub, or expose it publicly.**
It includes private internal photo, uploader, rating assignment and rater
identifiers (but not images or numerical ratings). The file is generated
with all evidence fields empty. Keep the original as a private draft.

The reviewer can reconcile the draft against existing permission records
without asking subjects to reupload photos or asking raters to rescore them.
Copy the draft to a new private file named `reviewed.json`. Use the same
pseudonymous `subject_key` for every photo of the same depicted person (even
if different contributors uploaded it), not the uploader's identifier. Fill
each selected photo's existing subject release reference, adult-verification
reference, image-use rights reference and independent-rating review reference.
The last item covers checking that each selected rater was independent of
the actual pictured person. Remove a portrait or individual vote for which
the evidence cannot be verified; never make up IDs or duplicate ratings.

For every selected rater, enter the reference to their actual permission for
reuse of those ratings. Remove unused rater grant rows. Leave the generated
IDs, bindings, source revision and minimum rating count unchanged. The
reviewer records their identity/reference, actual review reference, and
timezone-aware expiration `valid_until`, no later than the earliest selected
photo's `source_expires_at` and no later than any permission expiry. References
point to private underlying records that the reviewer must inspect; entering
a reference is not itself proof of consent. The scope is explicitly private
development experimentation, never commercial deployment.

After the independent review, use the digest of the exact reviewed file
recorded by the reviewer, without changing its bytes:

```sh
PIN="<SHA-256 recorded in the actual private review>"
dc exec -T api python -c "$(cat services/api/src/aevyra_api/studies/migration_preflight.py)" \
  --source-title Test1 --validate-authorization-sha256 "$PIN" < "$REVIEW_DIR/reviewed.json"
```

Only the second command's aggregate JSON may be shared for troubleshooting.
A successful match checks the current database snapshot, expiry, distinct
recorded raters and the exact selected artifact/assignment bindings. The
source revision and current rating threshold must be unchanged; a stale or
withdrawn record fails closed. It does not read image bytes or independently
verify offline permission documents. It records no new consent, copies no
photos, generates no training snapshot, and cannot enable a model. The next
materialization stage must repeat these live checks, verify stored photo
bytes and preserve withdrawal/expiry lineage before the research experiment
runs.

## Run the private V2 experiment in place

Once the roster's actual subject, image and rating permissions have been
independently reviewed, the legacy research runner can use the selected images and
their original primary ratings directly, **without reuploading, copying to a
training directory, exporting a dataset, or rewriting a historical receipt**.

Before the reviewer records the digest of `reviewed.json`, also enter the
`experiment_encoder` identifier and the corresponding private
`encoder_review_reference`. Both are initially null in the latest draft and
must be present for execution. For an already generated older draft, these two
fields can be added before the actual review. The allowed options are the
existing pinned DINOv2 extractor `dinov2-vits14-onnx-v1` or the existing
handcrafted baseline identified in the extractor registry. The documented
review must cover the selected encoder and intended private experiment;
the code verifies the installed pinned model bytes, not offline permission
documents. Do not run on real input if that evidence is incomplete.

Use the reviewed release's API image in a one-off research container during a
low-traffic period. The default storage path is the existing private
`study-development` volume. The encoder is loaded from the private
`models/pretrained` directory; no model is downloaded automatically.

```sh
# PIN is the exact SHA-256 recorded by the actual reviewer, not an invented approval.
dc run --rm --no-deps -T api python -m aevyra_api.studies.legacy_photo_experiment \
  --source-title Test1 --review-sha256 "$PIN" < "$REVIEW_DIR/reviewed.json"
```

The operator supplies the private reviewed roster via stdin so evidence
references are not command-line arguments. The runner refuses stale source
revisions, expired or withdrawn photos or ratings, changed artifact and
assignment bindings, digest mismatch, duplicate decoded images, missing
files and inputs outside 60–300 photos or the 128 MiB encoded-image budget.
It uses the original selected primary-vote mean on the 1–5 scale. It performs
the fixed-seed 80/20 photo-level experiment in memory and checks current
eligibility before extraction, before fitting and before returning the aggregate
report. No transaction is held during feature extraction or training.
A concurrent source withdrawal or revision change suppresses the report when
detected. No weights, individual predictions, private media or training
snapshot are written.

This is **not a public model or independent release evaluation**. The
original source fixture status stays immutable. The actual research permission
comes from separately reviewed documented grants, not the legacy fixture
receipt, the manifest schema or an account's upload approval. Commercial
release remains gated separately; a photo-level validation result cannot
replace the subject-grouped independent holdout required for release.

## Batch supplemental permission worksheets (offline operator workflow)

Use this if the actual depicted subjects and raters still need to confirm the
new private research use. No new uploads or scoring are needed. The existing
sample consent, uploader verification, and reference `001` are not substitutes
for actual permission. The worksheet is **not** a consent form or permission
record by itself.

Prepare the worksheets on the VPS using the trusted merged checkout and the
original private draft. Python 3.12 is sufficient; no package, service restart,
or database migration is needed. If the source revision changed, generate a
new draft and perform reconciliation again rather than editing the revision.

```sh
cd /opt/auvylen-b
umask 077
# Set REVIEW_DIR to the existing protected directory containing draft.json.
python3 scripts/legacy-supplement.py prepare \
  --draft "$REVIEW_DIR/draft.json" --directory "$REVIEW_DIR/supplement"
```

The command creates a new operator-owned mode-700 directory and mode-600 files.
Keep them on the trusted host; never send the entire roster to a participant,
chat, analytics service, or repository. The four files are:

- `portraits.csv`: one row per candidate photo, with immutable private IDs and
  integrity bindings, plus empty inclusion, subject, and evidence columns.
- `raters.csv`: one row per rater with empty inclusion and evidence columns.
- `assignments.csv`: read-only lookup of original photo-to-assignment-to-rater
  links, without scores. It is not used as an authorization input.
- `review.json`: empty review fields and the exact original draft digest.

### Collect and reconcile actual confirmations

Arrange an approved supplemental notice with the study operator before
collecting confirmations. Provide the operator's identity/contact, the specific
existing materials and intended private development experiment, what training
and evaluation entail, access and retention/expiry, and the actual process and
limits for withdrawal. Explain that declining will exclude the material. Do not
promise public or commercial reuse under this private-only process.

For each actual depicted adult, staff must securely show or identify only the
photos depicting that individual and obtain their explicit confirmation for the
specified private reuse. Verify adulthood from documented evidence, image-use
rights from the relevant rights holder, and link the confirmation to the actual
selected photo identifiers and bindings. Preserve the actual notice version,
confirmation record, date, scope, expiry, and any withdrawal limitations in
private evidence storage. If they decline, cannot be reached, or their consent
or rights cannot be verified, exclude their photos. A contributor who supplied
many people's photos cannot confirm on behalf of those people merely because
they uploaded them.

Similarly, each rater should confirm reuse of their own existing, specifically
identified ratings for the stated purpose. Keep the actual confirmation and
scope. The reviewer must check which rated images depict the rater (or have
another independence conflict) and exclude those assignments. Show each person
only their own relevant materials, not unrelated portraits, rater IDs or scores.
Use opaque references to these private records in the worksheet, not identity
documents, signatures, names or raw permission text.

After collecting and inspecting the actual confirmations:

1. In `portraits.csv`, set every `include` to exactly `yes` or `no`. For
   each yes, fill all four evidence references and a pseudonymous `subject_key`.
   The same depicted person must have the same key across photos; different
   people must have distinct keys even if the uploader is the same.
2. In `raters.csv`, set every `include` to exactly `yes` or `no` and
   fill the actual `rating_reuse_reference` for every yes. A yes applies only to
   assignments covered by the recorded grant. Exclude any non-covered or
   non-independent assignments using semicolon-separated assignment UUIDs in the
   photo's `exclude_assignment_ids` column. The original draft, not the lookup
   CSV, supplies the immutable assignments and binding hashes.
3. Leave identifiers, binding hashes and photo expiry values unchanged. Keep all
   original CSV rows, including no rows. Record the real reviewer and review
   reference in `review.json`, the selected reviewed encoder and encoder review
   reference, and a timezone-aware `valid_until` later than now but no later than
   any selected permission or photo expiry. The operator must also track any
   offline withdrawal and stop use/reconcile anew if it happens.

The assembler filters out declined records and refuses incomplete decisions,
missing evidence references, altered IDs/bindings, expired review lifetime, and
selected photos below the source rating floor. It never creates grants. If a
selected photo falls below the floor, exclude it or obtain further actual
authorization; do not lower the threshold.

```sh
python3 scripts/legacy-supplement.py assemble \
  --draft "$REVIEW_DIR/draft.json" --directory "$REVIEW_DIR/supplement" \
  --output "$REVIEW_DIR/review-candidate.json"
```

The resulting file is a **candidate**, not an approved review. The assembler
cannot independently inspect the referenced underlying evidence or establish the
depicted subject's identity. The reviewer must verify the final assembled
selection, actual records and restrictions, record the exact candidate SHA-256
only after that review, and use the live validation and experiment procedures
above with the approved file. The assembler reports only aggregate counts and
does not modify the database, create weights, or enable public scoring.

## Second-stage subject-grouped development evaluation

The fixed 80/20 result is a useful first measurement, not a release test. In
the opt-in `subject-grouped-nested-cv-v1` protocol, run the same reviewed
private inputs and pinned encoder through deterministic, repeated nested CV:

- At least 60 and at most 300 distinct portraits, at least 30 distinct
  documented depicted-subject keys. Every image of a recorded person stays
  in the same outer held fold. Exact duplicate images are still refused.
- Three repetitions of five outer subject-grouped folds. For each outer
  train partition, select ridge alpha by five **inner** subject-grouped
  folds on that partition, using the fixed 15-alpha grid (0.01–100,000).
  Training-only standardization and the original 1–5 rating scale remain.
- Compare tuned ridge, fixed alpha-100 ridge, and the outer-training mean
  and median. Each photo has one held-out prediction per repetition. Report
  per-repetition and mean MAE/RMSE, subject-macro MAE, rank correlation
  (undefined stays null), and MAE variation across repetitions. The three
  repetitions are not three independent cohorts; their variation is not
  a confidence interval. Baseline rank is intentionally not reported.
- A suggested full-development alpha is determined separately by grouped
  CV on all development subjects. It is a candidate for a future frozen
  development refit; its selection score is not an independent accuracy
  estimate or a fit on holdout data.
- Current eligibility is rechecked before every outer fold, before and
  after full-development alpha selection, and before publishing the report.
  An expired review or changed/withdrawn source aborts without a report.
  Feature extraction runs once. The matrix, predictions and fits remain
  in memory; no per-photo output or head/checkpoint is written.

The existing default is unchanged. To opt into nested CV, use the newly built
reviewed API image in a one-off research container:

```sh
dc run --rm --no-deps -T api python -m aevyra_api.studies.legacy_photo_experiment \
  --source-title Test1 --review-sha256 "$PIN" \
  --protocol subject-grouped-nested-cv-v1 < "$REVIEW_DIR/review-candidate.json"
```

Use this only with an actual, unexpired review whose scope includes the
additional private development analysis. The exact reviewed bytes and live
source revision must still match; if changed, reconcile and review anew. The
command never broadens the review's private-only scope.

### Remaining public release work (explicitly not implemented here)

- Separately review actual subject, image and rating permissions for model
  training **and public/commercial use**. The legacy fixture and its current
  private experiment review do not grant these rights. Do not change scope
  fields, repurpose the private checkpoint, or edit historical receipts to
  claim commercial permission.
- Freeze the development training/selection procedure before opening an
  independently collected, consented holdout. Aim for at least 30 different
  adult holdout subjects/photos, with no subject/image overlap with any
  development data and distinct documented independent human raters as
  required by the evaluation protocol. The existing native research checkpoint
  gate requires at least 30 test images and 10 test subjects, improvement
  over both baselines, Spearman at least 0.3, reviewed cohorts, pose review
  and lighting/crop/rotation checks. A successful nested CV cannot substitute
  for an independent holdout or the separate commercial release gate.
- Implement and audit the distinct authorized development/holdout
  checkpoint flow, including withdrawal/expiry lineage and revocation.
  The existing native research registry explicitly disallows commercial
  execution. The existing photo-check beta is version/provenance-specific
  to its older CLIP checkpoint and must not be repurposed by fabricating a
  release review for this DINOv2 model. A new reviewed production adapter,
  immutable artifact and independent approval are required.
- Preserve the current photo-quality and own-photo/18+ guards, protect the
  serving weights, measure VPS latency/memory, and verify a default-off flag
  and rollback before any approved public deployment. Never expose scores
  from an unauthorized checkpoint.
