# V1.2 private holdout

Use a new independent holdout study with a separate custodian. Keep the frozen
candidate and cleanup worker in the authorized environment. Complete the
evaluation within the earliest applicable authorization and retention deadline.
Never extend a review by editing timestamps. If the candidate expires, stop.
To outlive source expiry, apply a separate [retention authorization](derived-retention.md)
before building and registering the plan: it changes the seal and review digests.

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

## Operator helper on the Linux VPS

From the production checkout fetch main and use a reviewed full SHA in REV.
Run the script from that exact revision. The helper builds a separate API
image on first use and runs a one-off container. It does not restart services
or update the environment. Its settings reflect the Compose configuration
for the one-off container. Confirm the serving API uses the same settings.

```sh
git fetch origin main
git show "$REV:scripts/v12-preregister.sh" | bash -s -- "$REV" "$TITLE"
```

Default status mode checks only study metadata, including prior submissions
even after deletion, latest consent acceptance, custodian eligibility and
the real evaluation gate. Resolve all blockers before preparing the plan.
Use a unique exact title. Do not open uploads until registration is complete.

After documented review of the study, subject exclusion procedure and
private plan retention, verify the original local sealed receipt independently.
Use a root-only directory excluded from backups. The following command creates
a fresh private subdirectory in /root and prompts on the operator terminal
for the actual development and subject-overlap procedure review references.

```sh
git show "$REV:scripts/v12-preregister.sh" | bash -s -- "$REV" "$TITLE" prepare "$RECEIPT"
```

Keep the generated plan.json private and unchanged. Verify its SHA-256 against
the printed plan_sha256. Transfer only plan_sha256 and candidate_manifest_sha256
to the independent custodian through an authorized private channel. The
custodian verifies the commitments and registers them in the authenticated UI.
The helper does not register, approve or claim an attempt. A study can change
after the check. Registration still enforces its own live checks. The private
plan is outside worker cleanup. Remove it on withdrawal, expiry or when no
longer needed, whichever comes first.

For a registered retained candidate, use the [read-only registration check and
staging procedure](v12-infrastructure-readiness.md). The verifier uses the
existing plan and does not invoke the evaluation command.
