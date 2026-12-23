# V2 private photo-random development experiment

This experiment is an opt-in diagnostic, **not** the existing subject-grouped
native trainer or an independent release evaluation. It produces an aggregate
JSON report only. The fitted head is discarded; no checkpoint, preview
deployment, public score or production registry entry is created.

## Method

- With 90 distinct eligible photos, use 72 training and 18 validation images.
  SHA-256 ranking keyed by seed 42 makes assignments independent of CSV order
  or the numerical ratings. Changing the seed is a different experiment.
- Use an already-reviewed frozen DINOv2 extractor (or explicitly choose the
  existing handcrafted baseline for a smoke test); no weights are downloaded.
- Fit the standard native ridge head with one fixed penalty, alpha 100,
  training-only scaling and the original 1–5 or 1–7 label scale. No augmentation
  and no validation-based tuning in this initial experiment.
- Evaluate validation MAE, RMSE, Spearman and the training mean/median
  baselines. Report overlap in the supplied depicted-person identifiers.
  Report only aggregate counts, metrics and collection/split digests.
- Even if recorded overlap is zero, photo-level validation is not an
  independent holdout. Near-duplicate portraits or erroneous identities can
  inflate results. Formal selection and release continue to use the existing
  subject-grouped evaluation and reviewed independent holdout.

## Required private inputs

Run on a trusted research host, not on a production endpoint or GitHub Actions.
Use an immutable, rights-reviewed development snapshot, with `native_data.Collection`
plan JSON, native labels CSV and private image directory in the formats consumed
by the existing native trainer. The CSV is:

```
image,subject_id,rating,rating_count,rights_id,cohort
```

The original collection loader requires per-row rights references, stable
pseudonymous subject identifiers, ≥3 independent human ratings, valid scale,
bounded images and no exact decoded-image duplicates. The reviewed subject IDs
must refer to actual depicted people, not the uploader accounts. Do not
invent authorization, adulthood, subject IDs or independent ratings. Keep the
review record, images, labels and references off Git.

Separately supply a private review JSON conforming to `ExperimentReview`.
The authorized reviewer must verify the actual photo/annotation permissions,
adult documentation, subject mapping, current retention/withdrawal status and
exclusion of any independent holdout. The record pins:

- Exact SHA-256 of plan JSON and labels CSV bytes.
- `ordered_photos_sha256`: SHA-256 of the ASCII concatenation of the
  lowercase SHA-256 digests of the original image bytes **in label-row order**,
  not a sorted image set. This binds rating/portrait alignment.
- The reviewed encoder identifier, private review reference and reviewer,
  plus the required development-only and rights/holdout attestations.

The proof itself remains with the operator. The review fields are not evidence
of actual permission merely because the JSON validates.

```sh
python -m aevyra_inference.native_photo_experiment \
  --labels PRIVATE/labels.csv --images PRIVATE/images \
  --plan PRIVATE/native-plan.json --review PRIVATE/experiment-review.json \
  --encoder-root PRIVATE/reviewed-encoders
```

Replace the example paths with actual private reviewed files. A changed plan,
labels, photo bytes or photo/label association refuses the experiment. Use the
configured default DINOv2 only when its pinned bytes and review are available;
`--encoder` may explicitly select the existing handcrafted extractor using its
exact identifier and an approval for that encoder. No output weight file is
written.

The legacy Test1 preflight counts are **not** a reviewed snapshot.
Its 90 participant-photo metadata candidates and old ratings cannot be passed
directly to this trainer. Existing uploader receipts do not establish that the
uploader is the pictured person. Connect the actual depicted-person permission
and rating grants, preserve their withdrawal/expiry lineage, and materialize
only the reviewed eligible subset before running a real-data experiment.
