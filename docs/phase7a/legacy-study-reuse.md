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
