# Handoff: Stripe Checkout test mode for Credit packs

For cloud Claude Code working in `opsevener-cmd/auvylen`.

## Branch

Work on `stripe-checkout-test-mode` (based on `f0a86c8`). Read `docs/stripe-checkout.md`
first. Delete this handoff file in the PR once the items below are done.

## Already verified on this branch

- `uv run pytest`: 455 passed, 36 skipped (the 23 new tests are in `test_credit_purchases.py`)
- `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`: clean
- Migration 0018 upgrades on SQLite and passes `alembic check` in the test fixture

## Still to do before opening the PR

1. Run `npm test`, `npm run lint`, `npm run typecheck`, `npm run build` (the TypeScript
   contracts in `packages/contracts/src/index.ts` changed).
2. With Compose running in the remote environment: `uv run pytest --integration`, the
   migration and `alembic check` against PostgreSQL. Report honestly if unavailable.
3. Frontend in `apps/web` (not in the patch):
   - A "Buy Credits" section on the account page: `GET /api/v1/credit-packs`, then
     `POST /api/v1/credit-checkout` with Origin and CSRF headers like `/redeem`, then
     `window.location.assign(checkout_url)`.
   - A `/credits/purchase` page that reads `?purchase=` and polls
     `GET /api/v1/credit-purchases/{id}` every 2 s for up to about 60 s. It must not show
     success from `result=success` alone; only a `PAID` status counts.
   - Label everything "test mode" while `credits-*-test` packs are the only ones.
   - Hide the section when `/credit-packs` returns 404 (feature disabled).
4. Open the PR. Do not deploy and do not enable `STRIPE_CHECKOUT_ENABLED` on the VPS; Chmi
   does VPS operations.

## Guards that must stay

- Live keys (`sk_live_`), non-test sessions and `livemode: true` events are refused.
- Only the verified webhook grants Credits, in one transaction with a unique event receipt.
- No refund or dispute handling exists. Do not add it in this PR.
