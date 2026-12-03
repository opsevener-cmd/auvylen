# Account deletion (erasure)

Owner decision 2026-12-03: deleting an account removes its usage records (name, Credits and
test records) and keeps the photos the person uploaded voluntarily until they agree to
delete them. Both the account holder and the Owner can delete a standard account. The Owner
account itself can never be deleted.

## Entry points

| Who | Where | Checks |
| --- | --- | --- |
| Account holder | `/account` → **Delete account** → `POST /api/v1/account/delete` | Session, exact Origin + CSRF, password re-entry, typed `DELETE`, `account_delete` rate limit (5 / 5 min) |
| Owner | `/owner` → Users & Credits → **Delete account** → `POST /api/v1/owner/users/{public_id}/erase` | Owner role, fresh sign-in, CSRF, idempotency key, audit reason, retyped public user ID |

Only the account holder can tick **I agree to also delete the photos I uploaded**
(`delete_photos: true`). The Owner route always keeps photos.

## What happens (one transaction, `aevyra_api/erasure.py`)

Deleted:

- **Identity:** the login identifier becomes `deleted:<public_user_id>` (registration never
  accepts `:`), so the old name is free to register again. The password hash is replaced by
  a hash of a discarded random secret, every session is revoked, `disabled_at` and
  `erased_at` are set.
- **Credits:** any remaining balance is forfeited by one compensating
  `ACCOUNT_ERASURE` ledger entry (idempotency key `erasure:<public_user_id>`). The wallet
  ends at 0 and still reconciles. No ledger row is edited or deleted.
- **Test records:** photo-check analyses and consents, Credit analysis results (analyses
  without a free grant are deleted), research grant, research job payloads/results.
  Queued or running jobs are cancelled, and unreferenced jobs are deleted.
  Aesthetic analyses are marked deleted, and the worker's existing retention purge removes
  their private images and rows.

Kept unless the holder agreed (`delete_photos`):

- Phase 7A study portraits. With agreement, each study membership goes through the existing
  audited study withdrawal (photos erased through the garbage outbox, ratings cancelled).
- Phase 4B preference datasets/images, ratings and personal models. With agreement, they are
  soft-deleted and the existing purges remove files first, then rows.

Kept photos still follow their existing retention expiry.

Always kept (append-only by database trigger): Credit transactions and redemptions, admin
audit, free-analysis grants, study consent versions/receipts/audit. They stay linked to the
tombstone row, which holds only the pseudonymous `public_user_id`.

Each erasure writes an `account.erase` admin audit record with the initiator (`self` or
`owner`), whether photos were deleted and per-table counts. No password or name is recorded.

After erasure, the Owner list shows the account as `deleted` (filter **deleted**).
Restore, research and Credit actions on it return 409.

## Migration

`0014_account_erasure` adds the nullable `users.erased_at` column. Back up before applying
it on the VPS, following the existing update flow. Downgrade refuses once any account has
been erased.
