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
