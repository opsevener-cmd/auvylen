# V1.2 private holdout

Use a new independent holdout study with a separate custodian. Keep the frozen
candidate and cleanup worker in the authorized environment. Complete the
evaluation within the earliest applicable authorization and retention deadline.
Never extend a review by editing timestamps. If the candidate expires, stop.

Before any upload, document the development review and independent subject
exclusion procedure. In the private API environment call
`aevyra_api.studies.v12_holdout.build_plan` with the database engine, Settings,
holdout UUID, V1.2 **seal** SHA-256, candidate SHA-256, development review
SHA-256, development reference and subject overlap review reference, in order.
This reads only development material. Keep the resulting
`plan.model_dump_json().encode()` private. Use its exact SHA-256 for registration
and the seal SHA-256 as candidate_manifest_sha256. Keep the exact bytes for
all stages. Do not publish development fingerprints or references.

Run in the research container with private plan bytes on stdin:

```sh
python -m aevyra_api.studies.holdout_evaluation --mode real \
  --plan-sha256 "$PLAN_PIN" --readiness-only < "$PRIVATE_PLAN"
```

Readiness uses generated pixels and does not authorize a holdout. Have the
custodian register the plan before any upload, check adult participation and
independence from development subjects including different photos of the same
person, and complete the existing collection, sealing and approval workflow.
Fingerprints alone cannot verify identity. For preflight replace
`--readiness-only` with `--seal-sha256 "$HOLDOUT_SEAL" --preflight-only`.
This second seal belongs to the study. Only after successful preflight and
authorization remove --preflight-only for one aggregate evaluation. The
approval window must end by the candidate expiry. Do not pass a native model
directory or historical V1 inventory.

Interpret aggregate errors on the 1–7 scale against mapped human means.
Quartile groups retain ties and omit small subgroups. No V1 comparisons,
commercial approval, serving changes or individual results are produced.
