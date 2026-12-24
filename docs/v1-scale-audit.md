# V1 score scale audit (private development only)

The shipped `clip-b32-q8-ridge-all197-v1` head is calibrated and is displayed on a
1–7 scale. The selected Test1 primary human votes are on 1–5. The original head
training labels and conversion lineage are not established by the checkpoint's
byte digest. A small score range alone is not proof of scale mismatch.

The operator-only audit reads a separately reviewed private roster and scores
the existing approved photos in place, with the same pinned V1 checkpoint,
ONNX encoder, preprocessing and L2 normalization as inference. No Gemini score,
AI-derived label, new upload, checkpoint write, photo export, flag change or
database mutation is involved. It compares two fixed hypotheses against the
original selected human vote means:

- Current output: clamp the raw calibrated V1 output to 1–7.
- Alternative hypothesis ONLY: if the raw output were already a 1–5 score,
  clamp to 1–5 and map it onto 1–7 using `1 + 1.5 * (score - 1)`.
- Human comparison target: the original 1–5 mean mapped by the same explicit
  endpoint-preserving formula. This assumes evenly spaced ordinal score
  anchors for comparison; it is not evidence that the rating populations,
  questions or semantics are interchangeable.

Both cases report aggregate mean, range, population SD, signed bias, MAE, RMSE
and tie-aware Spearman. The raw prediction's rank correlation, out-of-range
counts and summary are also reported. A positive affine mapping does not repair
rank reversals; clipping can introduce ties. Lower MAE alone does not establish
the original training scale. A scale adjustment must not be released based on
this diagnostic alone. The historical 197 training subjects are not known to
be disjoint from Test1, and Test1 is development material, not an independent
test. There is no automatic candidate selection or calibration.

## Required private review and execution

Use the private reviewed-roster procedure in
[legacy-study-reuse.md](phase7a/legacy-study-reuse.md), including verified adult
identity, rights, subject grouping, primary independent human rater
permissions, current expiry and source revision. The reviewer must explicitly
cover evaluation of the fixed `clip-b32-q8-ridge-all197-v1` encoder **and head**
on these photos in the private development scope, recording that exact value
as `experiment_encoder` and the actual `encoder_review_reference`. A previous
DINOv2 experiment review or public V1 weight approval is not this permission.
Do not alter an already approved file or reuse its old digest. The private
reviewer must record the exact new reviewed digest. Code checks bindings rather
than offline evidence; there is no grant or commercial clearance.

After review, use the reviewed API image which contains this command and the
existing pinned private V1 weights; run during low traffic in a one-off
research container:

```sh
cd /opt/auvylen-b
dc() { docker compose --env-file .env.production -p auvylen-b -f docker-compose.prod.yml --profile research "$@"; }
dc run --rm --no-deps -T api python -m aevyra_api.studies.v1_scale_audit \
  --source-title Test1 --review-sha256 "$PIN" < "$REVIEW_FILE"
```

Here PIN and REVIEW_FILE refer to the actual new private review, not placeholder
or invented approvals. Only the aggregate JSON may be shared. The runner checks
live eligibility before reading, repeatedly during scoring, and before metrics
are returned, rejects changed or expired records and duplicate decoded photos,
and requires 60–300 photos and 30 documented depicted subjects. No private
predictions or images are written. It is not a live website request test;
production serving stays untouched.

For V1.1, use a separate reviewed human-label development fit with explicit
label scale, subject-grouped validation, a frozen procedure and a genuinely
independent holdout before any release. Preserve the current V1 and Gemini
switches and provenance-specific release requirements.
