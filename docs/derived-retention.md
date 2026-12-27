# Data retention: automatic expiry, withdrawal and derived artifacts

Source photos and ratings are deleted on the schedule fixed for their study (30 days by
default). Nothing here changes that. A sealed V1.2 candidate contains training embeddings,
so by default it is deleted with its source. It may outlive scheduled expiry **only** under
a separate reviewed authorization with its own end date.

## What ends a retained candidate

| Event | Source data | Original seal | Independently authorized seal |
| --- | --- | --- | --- |
| Scheduled photo expiry | deleted | deleted | kept until its own `valid_until` |
| Withdrawal, by any verified participant | deleted | deleted | deleted, `withdrawal` |
| Account deleted, photos kept or not | per [account deletion](account-erasure.md) | deleted | deleted, `eligibility_changed` or `withdrawal` |
| Verification revoked or account disabled | unchanged | deleted | deleted, `eligibility_changed` |
| Photo deleted or rejected, new consent version, any other study revision | per action | deleted | deleted, `source_changed` |
| Operator runs `--revoke` | unchanged | deleted | deleted, `permission_revoked` |
| `valid_until` reached | unchanged | deleted | deleted, `authorization_expired` |
| Bytes missing, damaged or never activated | unchanged | deleted | closed, `artifact_unavailable` |

Access is refused at the next check. The worker deletes the file within about a minute.
Unknown changes count as withdrawal, not expiry: opening the study, a new upload or a new
rating also ends retention, so leave the source study closed. An unverified newcomer
joining does not. Changing the minimum rater setting or switching research off also ends it.

## Records

All are append-only rows in `collection_audit`; no migration is needed.

- `study.automatic_retention`: written only by the scheduled purge, with the exact revision.
- `study.derived_retention_authorized`: digests, source revision and dates. Its request key
  is the single-use `authorization_id`.
- `study.derived_retention_ended`: exactly one per authorization, with the reason above.
  An ended authorization stays ended, even if the file is restored.

Evidence references stay in the private grant and are not copied to the audit.

## Authorizing a period

Do this while the original seal is live, and **before** registering a holdout plan, because
the seal and review digests change. The updated worker must be running.

1. Draft into a protected file:
   `python -m aevyra_api.studies.v12_retention_operator --seal-sha256 "$SEAL_PIN" --draft > "$GRANT"`.
   The draft has empty evidence and is refused as it stands.
2. A reviewer confirms that participants, raters and the encoder licence permit keeping
   embeddings and photo fingerprints after the photos are deleted, and until when. They fill
   in the references, `permission_register_sha256` (digest of the private permission
   register), `valid_until`, `permission_until` and the three confirmations. **The code cannot
   verify this evidence.** Consent to a study with a 30-day limit is not by itself that permission.
3. Pin the finished file separately, then apply it once:
   `python -m aevyra_api.studies.v12_retention_operator --seal-sha256 "$SEAL_PIN" --grant "$GRANT" --grant-sha256 "$GRANT_PIN"`.
   Keep the printed receipt; the preregistration helper accepts it.

The weights stay byte-identical. The per-account roster is replaced by photo fingerprints,
the mean and median rating, and one digest of the verified participants. A retained seal
cannot be extended again; a longer period needs a new reviewed candidate.

To end it early: `python -m aevyra_api.studies.v11_seal_operator --v12 --revoke`. The file
is deleted even if the database is down; the command then fails, and the worker closes the
audit record later.

An older worker does not know this format and deletes the seal. Deploy the worker first,
and expect a code rollback to end retention. V1.1 seals keep their source-bound lifetime.
Seal copies held outside the private directory, and the private holdout plan, are not
cleaned up automatically.
