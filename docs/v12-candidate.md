# V1.2 private candidate

Use the same pinned CLIP vision encoder and reviewed Test1 manifest as the
human-only development run. The fixed kernel uses gamma 1 and alpha 0.1.
Map the human mean from 1–5 to 1–7, fit centered kernel ridge, apply 1.25
gain about the training mean and clip to 1–7. No legacy rating weights,
alternate encoder or provider scores enter this fit. The CLI accepts the
previously reviewed CLIP bundle identifier for the encoder. Confirm that the
review covers this use. Development comparisons informed recipe selection
and cannot establish generalization.

1. In the private research API container run
   `python -m aevyra_api.studies.v11_experiment --v12-preview --review-sha256 "$REVIEW_PIN" < "$REVIEW"`.
   Record the digest and vision pin privately. Preview writes nothing.
2. Before persistence, review retention of embeddings and the roster,
   withdrawal monitoring, backup exclusion and deletion. Use a new grant
   with format `auvylen-v12-private-storage-review-v1`, scope
   `private_rbf_embeddings_and_review_retention`, candidate_sha256,
   clip_vision_sha256, review_sha256, source_revision, valid_until,
   storage_review_reference, withdrawal_review_reference and backup_excluded
   set to true. Pin the reviewed JSON independently. A V1.1 grant cannot be reused.
3. Run an updated cleanup worker on the same private volume. Once only,
   run `python -m aevyra_api.studies.v11_seal_operator --v12 --prepare-directory`.
   Verify the worker refreshes cleanup.ready in v12-private-candidate.
   Keep the worker running through deletion. Repeat preview with
   `--storage-grant "$GRANT" --storage-grant-sha256 "$GRANT_PIN"` using a
   private read-only mount. Retain the returned seal digest separately.
4. Run `python -m aevyra_api.studies.v12_probe --seal-sha256 "$SEAL_PIN" --candidate-sha256 "$CANDIDATE_PIN"`
   for generated-image parity only. No consumer route or independent evaluation is enabled.
5. On offline withdrawal or before rolling back the cleanup worker run
   `python -m aevyra_api.studies.v11_seal_operator --v12 --revoke`
   and verify deletion. Omitting --v12 targets the old slot. A stale worker
   lease refuses access but cannot delete data while the worker is stopped.
6. The seal is deleted when its source photos expire. Keeping it longer needs a
   separate reviewed authorization; see [derived retention](derived-retention.md).
