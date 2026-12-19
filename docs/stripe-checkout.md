# Stripe Checkout for Credit packs — test mode only

Status: implemented for **Stripe test mode**. No real funds can move: settings refuse any
secret key that is not `sk_test_`/`rk_test_`, session creation refuses a non-test session,
and the webhook processor rejects `livemode: true` events. Going live needs a recorded owner
decision, a legal entity that may receive the money, real prices, refund and dispute
handling, and a change that lifts these three guards together.

## Flow

1. `GET /api/v1/credit-packs` (signed in) lists active `credit_packs` rows. Prices are
   integer minor units from the database; the browser never sends a price.
2. `POST /api/v1/credit-checkout` `{"pack_slug": ...}` (signed in, exact Origin, CSRF,
   rate limited) commits a `credit_purchases` row (`CREATED`), then asks Stripe for a
   Checkout Session with `Idempotency-Key: auvylen-purchase-<public id>`, stores the session
   ID (`PENDING`) and returns `checkout_url`. The browser redirects there.
   `payment_method_types` is not sent, so Checkout shows the methods enabled in the
   Stripe Dashboard (cards, Apple/Google Pay, Alipay, PayPal...).
3. Stripe returns the buyer to `STRIPE_RETURN_URL/credits/purchase?purchase=<id>&result=...`.
   **That redirect proves nothing.** The page polls `GET /api/v1/credit-purchases/<id>`
   (owner only; other users get 404) until it reads `PAID`, `EXPIRED` or `FAILED`.
4. `POST /api/v1/payments/webhooks/stripe` is the only path to `PAID`. It verifies the
   `Stripe-Signature` header (HMAC-SHA256 over `t.` + raw body, 5-minute tolerance, any
   `v1` may match so secrets can rotate), then in one transaction: locks the purchase,
   inserts a unique `payment_events` receipt (`provider='stripe'`, Stripe event ID), checks
   `livemode`, `client_reference_id`, `amount_total` and `currency` against the purchase,
   locks the wallet and appends a `PURCHASE` ledger entry keyed
   `stripe-purchase:<public id>`.

Handled events: `checkout.session.completed` (credits only when `payment_status` is
`paid`), `checkout.session.async_payment_succeeded`, `checkout.session.async_payment_failed`
(→ `FAILED`), `checkout.session.expired` (→ `EXPIRED`). Others return
`{"outcome": "ignored"}`. Duplicates and mismatches return 200 with `duplicate` /
`rejected` so Stripe does not retry deliveries that cannot change; a bad signature is 400.

If the session call times out after Stripe created the session, the purchase is `FAILED`
with no session ID. A later paid event that names it in `client_reference_id` still
grants the Credits: payment evidence wins over the local failure.

## Frontend

- The account page's Credits section shows "Buy Credits" when `GET /credit-packs` answers;
  a 404 (feature disabled) hides it. Packs named `credits-*-test` are labelled test mode.
  Buying posts `/credit-checkout` with the CSRF token, then calls
  `window.location.assign(checkout_url)`; the browser only follows HTTPS URLs on
  `checkout.stripe.com`.
- `/credits/purchase?purchase=<id>` polls `GET /credit-purchases/<id>` every 2 s, up to 30
  times, and shows Credits as added only for `PAID`. `result=success` changes nothing;
  `result=cancelled` checks once. After the limit it offers "Check again".
- The development proxy allows only these three routes. The webhook is never proxied by
  Next.js; production Caddy sends `/api/*` straight to FastAPI. `Caddyfile.pilot` does not
  route purchases.

## Not implemented

- Refunds, disputes and `charge.refunded`: they need compensating ledger entries (which
  may drive a balance negative if the Credits were spent) and a separate design.
- Real prices: migration 0018 seeds placeholders (10 Credits £1.99, 30 Credits £4.99).
- Account erasure keeps `credit_purchases` rows, like other append-only financial records.

## Setting up test mode

1. Stripe Dashboard → test mode → Developers → API keys: create a restricted key with
   write access to Checkout Sessions (`rk_test_...`).
2. Developers → Webhooks → add endpoint `https://<site>/api/v1/payments/webhooks/stripe`
   with the four events above; copy its signing secret (`whsec_...`).
3. In the deployment env file: `STRIPE_CHECKOUT_ENABLED=true`, `STRIPE_SECRET_KEY`,
   `STRIPE_WEBHOOK_SECRET`, `STRIPE_RETURN_URL=https://<site>`. Run migration 0018.
4. Pay with test card `4242 4242 4242 4242`, any future expiry and any CVC; test Alipay and
   PayPal with the authorize/fail buttons Stripe shows in test mode.
