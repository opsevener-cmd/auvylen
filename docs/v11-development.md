# V1.1 development evaluation

V1.1 evaluates whether a new human-trained regression head improves agreement with the Test1 human panel. The product scale stays 1–7. The existing model, Gemini screening, thresholds, and serving flags are outside the candidate path.

## What the V1 audit establishes

- **Known serving path.** The pinned Xenova CLIP ViT-B/32 quantized ONNX graph consumes one EXIF-oriented RGB portrait. Preprocessing resizes the short edge to 224 with bicubic interpolation, center-crops with integer offsets and uses CLIP normalization and float32 NCHW. The 512-dimensional image embedding is L2 normalized before applying the affine ridge head. The file contains calibrated coefficients and intercept. Serving clips once at 1 and 7. [Serving code](../services/inference/src/aevyra_inference/photo_ridge.py)
- **Missing training evidence.** The original trainer, its input manifest, per-source labels, subject split, scale transforms and calibration fit are absent from this checkout. Documentation names London, Canada and synthetic training material and cites an aggregate range. Neither that range nor the filename establishes the target scale. Obtain the original training manifest and code, and compare the rating instruments, preprocessing, normalization, grouped splits and whether calibration used unseen subjects before asserting a historical mismatch. [Artifact staging and checks](photo-check.md#operator-checks-and-live-switch)
- **Test1 target.** The runner selects verified primary human votes under the reviewed private roster. It requires the original 1–5 instrument, averages the approved independent votes per image, and maps the mean by `1 + 1.5 × (mean − 1)`. This fixes the two endpoints for comparison and assumes evenly spaced anchors. It does not establish that the historical V1 panel measured the same thing. External and AI annotations are outside the training reader.
- **Ranking versus scale.** A positive affine mapping preserves order. Clipping can create ties. PR #57's fixed scale hypothesis is a diagnostic for systematic scale error. The comparison here uses the actual pinned V1 prediction and prioritizes ranking when selecting candidate fits.

## Comparison

For each of three repeated five-fold subject splits, all images of a subject stay together across the outer validation boundary. Within each outer training fold, a separate five-fold subject split selects encoder, kernel and positive penalty by mean within-fold Spearman on raw predictions. Product-scale MAE breaks metric ties. Further ties prefer linear ridge and stronger regularization. Input order is fixed by photo digest and grouping uses the existing deterministic subject splitter.

CLIP is the first candidate encoder. DINOv2 can compete only after a separate approved review of the same roster. Both are frozen. Standardization is fit on each training fold, and linear and RBF kernel ridge share the same penalty grid. This is sized for 60–300 reviewed portraits and runs on CPU. A GPU is unnecessary for these fits.

Report Pearson, tie-aware Spearman, MAE and RMSE for the pinned V1 and the selected V1.1 procedure over the same pooled held predictions in each repeat. Both headline outputs are clipped to the 1–7 product scale. Compare MAE and RMSE to the training-fold human mean and median; these constants do not predict within-fold rank, so no correlation is reported for them. The V1 and V1.1 reports include prediction mean, standard deviation and signed bias to detect compression and systematic under-scoring. Raw Spearman is reported separately to expose ties from clipping. The original V1 may have been exposed to some Test1 subjects, so this comparison is development evidence with unknown historical overlap. The suggested full-development recipe is derived separately and carries no additional performance estimate.

## Calibration and blending control (protocol v2)

Re-use the identical outer subject folds from the original development
comparison. Fit three monotone transformations of the pinned V1 raw score on
each outer training partition only, before scoring its held subjects:

- `v1_offset`: match the human training mean with a constant offset.
- `v1_affine`: nonnegative least-squares slope with an intercept, preventing
  a reversal of the original ranking. Zero training variance falls back to
  the training mean.
- `v1_spread`: match the human training mean and population standard deviation
  by a nonnegative affine transformation. This may improve spread at the
  expense of pointwise error; it is not the least-squares fit.
- `v11_blend`: a prespecified 50/50 average of the fold-fitted affine V1 and
  new V1.1 head raw predictions, clipped once to 1–7. No held-label tuning
  of blend weight is performed.

The original ranking-first nested V1.1 head search is unchanged. All four
controls are evaluated on identical held subjects, with the same aggregate
metrics as V1 and V1.1. Within a single fit a positive affine transform
preserves order; clipping, a zero slope, or pooling predictions from different
folds can change measured ranks. This is a development follow-up, not an
independent test or release decision. No prediction or calibration
coefficient is persisted. Compare controls with the pinned V1 and trained
candidate before selecting which recipe to freeze for independent validation.

## Run in the authorized private research environment

Use the existing [Test1 authorization procedure](phase7a/legacy-study-reuse.md) with the exact review scope for V1 evaluation and V1.1 development. If comparing DINOv2, provide its own pinned review covering the same portrait, rater and vote roster. Both reviews must be current. Keep references, images, individual votes and weights in the authorized environment. The runner checks live eligibility before reads, between extraction batches, at each outer fold and before it returns aggregate results. It verifies the V1 head and graph pins without enabling serving.

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 uv run python -m aevyra_api.studies.v11_experiment \
  --review-sha256 "$TEST1_V1_REVIEW_SHA256" < "$TEST1_V1_REVIEW"
```

To add DINOv2, supply both `--dinov2-review "$TEST1_DINOV2_REVIEW"` and `--dinov2-review-sha256 "$TEST1_DINOV2_REVIEW_SHA256"`. The aggregate report pins the reviews, exact V1 artifacts, and split. Photos, embeddings, weights and per-image predictions are not written. Give precedence to consent, retention and withdrawal checks if the run is refused.

## VPS execution without a production rollout

After the PR is merged and its CI passes, use the exact reviewed main revision
in a separate worktree. Build only an API image with a distinct research tag and
run it as a one-off container on the existing Compose project during low traffic;
do not change the production env file, current image tag, serving switches, or
running service containers. This example assumes the owner is in the existing
VPS checkout and has already configured the approved private roster and its pin:

```sh
cd /opt/auvylen-b
git fetch origin main
REV=$(git rev-parse origin/main)
WORK=$(mktemp -d /opt/auvylen-v11-research-XXXXXX)
git worktree add --detach "$WORK" "$REV"
TAG="research-v11-$(git rev-parse --short "$REV")"
rdc() {
  IMAGE_TAG="$TAG" docker compose --env-file /opt/auvylen-b/.env.production \
    -p auvylen-b -f "$WORK/docker-compose.prod.yml" --profile research "$@"
}
rdc build api
rdc run --rm --no-deps -T api python -m aevyra_api.studies.v11_experiment \
  --review-sha256 "$TEST1_V1_REVIEW_SHA256" < "$TEST1_V1_REVIEW"
```

Run the pinned CLIP-only comparison first. Additional encoders require
separately reviewed scope and memory capacity. Do not run `up` or `down` for
this research invocation. Report only aggregate result JSON or a safe error
class. If the one-off container is killed by its resource limit, investigate
available resources before retrying; do not raise production limits.

## Fixed candidate preview (no persistent checkpoint)

The selected development recipe is the equal-weight blend of the nonnegative
affine-calibrated pinned V1 and a new CLIP RBF kernel ridge head with gamma 1
and alpha 0.1. Keep the original 1–5 human votes, map the averaged targets to
1–7, use the same normalized CLIP features and feature scaling as development
evaluation, and clip once after blending. Full-development fitting is not
another accuracy estimate. The suggested recipe is frozen for this candidate;
if it changes, assign a different recipe and candidate version.

A separately reviewed, current CLIP-only private roster can exercise the fixed
recipe with the same isolated one-off container, adding
`--candidate-preview` to the existing command. This fits in memory, encodes a
strict fixed-layout little-endian float64 artifact, verifies its size and
digest, and emits only the aggregate recipe and candidate fingerprint.
No weight file is created. The exact bytes depend on the reviewed inputs and
numerical runtime; a preview hash is not a durable sealed checkpoint.

**Sensitive derived material:** the full RBF artifact includes standardized
training embeddings, not just regression coefficients. Do not write it to the
repository, export it, or use it in public serving. A separate review of
derived-material retention and private storage is necessary before persisting
the candidate. The storage and evaluator must check live authorization,
source revision, withdrawal and expiry, delete or revoke stale artifacts,
and verify the pinned encoder, old V1 head, candidate bytes, and provenance.
The preview remains memory-only unless the separate private sealing
procedure below is explicitly requested.

## Protected candidate seal (not a release)

The explicit seal mode stores the exact candidate bytes, original approved
review and separate storage grant in **one private, immutable slot**. It
requires the current candidate digest from a preview; a different numerical
runtime or changed input which produces a different digest is refused.
The envelope binds the two pinned reviews and exact candidate bytes. Its
separate SHA-256 is the future custody commitment. It is not a public/native
checkpoint and is not yet accepted by the sealed holdout evaluator.

The slot is a sibling of the existing model and upload directories on the
production private volume (default `/var/lib/auvylen/v11-private-candidate`).
The existing application backup archives only the uploads and models trees;
**exclude the private candidate slot from all other host, volume, snapshot and
backup systems as well.** The operator must review that exclusion and the
actual storage security, offline withdrawal monitoring, permissions for the
RBF training embeddings and review copy, and permission lifetime before use.
No private data or reference enters Git. This is private filesystem storage,
not cryptographic erasure or a guarantee against a privileged VPS operator.

The directory is mode 0700, and the seal and cleanup marker use mode 0600.
The Linux worker takes the same directory lock, checks the current review
and source revision at its existing minute cleanup interval and invalidates
or deletes the candidate if the review expired or the source changed.
A missing/stale cleanup marker prevents sealing and opening; dependency
failures invalidate the lease instead of claiming successful cleanup.
Physical deletion may be delayed during outages; immediately revoke offline
withdrawals using the private operator command. Never reuse a restored or
copied candidate. The mode exposes no HTTP route and does not change scoring
flags, billing, or V1.

Before real sealing, obtain a separate actual storage review and pin its
exact private JSON bytes. The storage-grant schema in `v11_seal.StorageGrant`
requires format `auvylen-v11-private-storage-review-v1`, scope
`private_rbf_embeddings_and_review_retention`, exact preview
`candidate_sha256`, development `review_sha256`, `source_revision`, exact
`v1_head_sha256` and `v1_vision_sha256`, timezone-aware `valid_until` no later
than the current development review, actual `storage_review_reference` and
`withdrawal_review_reference`, and `backup_excluded: true`. These fields
bind documented review decisions; they do not create permission. Do not
invent evidence or extend the source review. The operator must ensure the
worker with this cleanup implementation is deployed and healthy on the same
private volume **before** storing anything. Merging does not deploy a worker.

Only after those prerequisites, use the exact reviewed revision in the
production Compose project and prepare the private slot once, without
changing any serving switch:

```sh
rdc run --rm --no-deps -T api python -m aevyra_api.studies.v11_seal_operator --prepare-directory
```

Wait for a successful worker cleanup pass. The one-off candidate command
requires both the exact storage review pin and the existing development pin.
The grant should be mounted read-only in the one-off container; use the
operator's trusted private path, never arguments containing evidence text:

```sh
rdc run --rm --no-deps -T --volume "$PRIVATE_STORAGE_GRANT:/run/v11-storage-grant.json:ro" api \
  python -m aevyra_api.studies.v11_experiment --candidate-preview \
  --review-sha256 "$TEST1_V1_REVIEW_SHA256" \
  --storage-grant /run/v11-storage-grant.json --storage-grant-sha256 "$STORAGE_GRANT_SHA256" \
  < "$TEST1_V1_REVIEW"
```

The returned JSON contains only aggregate pins and status. A successful seal
sets `candidate_persisted` and `checkpoint_written` true, but not independent
evaluation, commercial clearance or release eligibility. The slot refuses
replacement; revoke explicitly before generating a differently reviewed
candidate. For an offline permission withdrawal or early cleanup:

```sh
rdc run --rm --no-deps -T api python -m aevyra_api.studies.v11_seal_operator --revoke
```

Never begin real holdout recruitment on the strength of this storage change.
Independent evaluator compatibility, separate custody, evidence of no V1
training-subject overlap, independent validation and release review remain
open.

## Independent release validation

Keep an independent custodian-held cohort outside Test1 and all development runs. Before any release evaluation, clear overlap with documented V1 and V1.1 training subjects, collect separate authorization, freeze the winning recipe and exact fitted artifact, and preregister the two models, scoring scale and metrics before the holdout opens. Block release if training overlap cannot be ruled out. The existing sealed evaluator is tied to its own candidate format and scale. It requires a separately reviewed compatibility change before it can evaluate these two product scorers on the same valid seal. This development runner cannot open or consume that holdout and grants no release clearance.

