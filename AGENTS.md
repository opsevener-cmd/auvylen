# Auvylen engineering rules

The brand rename is cosmetic. Retain legacy Python import paths, database/product IDs,
Compose project names, environment names and scoring fixture bytes as documented in
docs/brand-rename.md. Do not "clean up" these identifiers with a global replacement.

Auvylen is intended to become a paid production application. Financial correctness,
privacy, authorization and model provenance eventually take priority over development
convenience. Preserve completed **Phase 4A**. For what
exists today, start with [README.md](README.md). The original research scope is **Phase 4B: Custom AI
Preference Learning**, authorized by [the master instruction](docs/history/phase4b-master-instruction.md).
In a local Windows session, perform recovery and cloud preparation only. Implement and
test resource-intensive Phase 4B work in an available remote development environment.
Follow [the cloud development handoff](docs/cloud-development.md); never silently fall
back to Windows/WSL or local Docker. No cloud environment or paid server is assumed.

## Boundaries

- Keep the frontend in `apps/web`, HTTP orchestration in `services/api`, scoring in
  `services/inference`, shared wire contracts in `packages/contracts`.
- Never commit secrets or credentials other than clearly labelled local-only examples.
- Never expose model weight files to the browser.
- Never fabricate production model outputs or make unsupported accuracy claims.
- Never tightly couple business logic to one AI model.
- Never silently swallow exceptions. Handle expected failures explicitly; log safe event
  names and error classes, without exception text that could contain secrets.
- Never log authentication tokens, request payloads or connection URLs.
- Never create unversioned database schema changes. Use Alembic; do not call `create_all`
  during application startup.
- Never commit downloaded research code, real model weights, private images or datasets.
  Phase 4B may install reviewed dependencies/weights remotely after verifying both code
  and weight licenses; do not download these to the user's Windows computer.
- Production runs on the owner's Linux VPS (`/opt/auvylen-b`, Compose project `auvylen-b`), never on the user's
  Windows computer. Merging does not deploy. Never change production without the owner's approval, and
  never claim a deployment you have not verified.
- Keep custom-model contracts independent from removable third-party providers. Missing adapters/weights must report unavailable; never fabricate real predictions.
- The mock engine must remain explicitly synthetic and disabled in production.
  Phase 4B now includes the reviewed first-party visual rating baseline; see
  docs/custom-preference-models.md and docs/pretrained-representation.md. Custom training and inference are non-commercial
  research operations and use the registry research policy gate. Unavailable external
  models must stay unavailable.
- Phase 6 (authorized by the user on 2026-10-26) adds the first-party aesthetic
  rating-distribution model; see docs/aesthetic-scoring.md. It stays disabled until an
  authorized human-rated dataset produces a checkpoint that passes the release gate and the
  user approves pinning it. Never train on distributions derived from mean scores, never
  infer adulthood from appearance, and never enable synthetic checkpoints outside
  development/test.
- Phase 7A study collection (owner decision 2026-12-02) may gather consented adults'
  portraits and 1-5 ratings for **commercial** training of the Phase 6 model, only under a
  published consent version that states commercial use and passed review, with real
  collection enabled by the operator and a review reference. Age is documented by staff,
  never inferred. Study data never enters Git, PRs, issues or Actions artifacts. The paid
  score uses the DINOv2 ViT-S/14 extractor (Apache-2.0 weights); the ImageNet-trained
  MobileNet is research only and the release gate refuses it for real data
  (`extractor_not_commercial`). No score is sold until the release gate passes. Phase 4B personal models stay non-commercial.
  Since 2026-12-03 (owner decision) enrollment is open: any signed-in user may join an OPEN
  study by accepting its consent, with no invitation code; staff verification still gates
  uploads and ratings. The Owner may rate development studies without self-verification.
  Routine study moderation (create, open/pause/close, verifying participants and portraits)
  needs no fresh sign-in; publishing consent, deleting portraits and exports still do.
- Never use SCUT-FBP5500, MEBeauty, the Chicago Face Database or any other dataset that is
  non-commercial, lacks subject consent or may include minors in any production or
  user-facing path, including the photo check. The release gate refuses them
  (`rights_failures` in `aesthetic_checkpoint.py`). The local scoring pipeline stays
  disabled until a licensed, consented adult dataset passes that gate.
- Photo check (owner decisions, 2026-11-25 and 2026-11-27; see docs/photo-check.md). It gives
  photo-technique feedback plus appearance feedback, on the Gemini API Standard paid tier only
  (never the free or Contributor tier).
  - Two model slots: free checks use `GEMINI_MODEL`; checks paid with Credits, and the
    Owner's, use `GEMINI_MODEL_ADVANCED`. Both default to `gemini-3.5-flash-lite` (owner
    decision 2026-12-02, after Gemini 4 Hydrogen's thinking limits broke checks).
    Both get the same prompt, safety rules, refusals and quality gate. Budget reservations and
    spend use the chosen model's own token prices, and the lowest thinking level that returns
    valid JSON, to keep output cost down.
  - Two stages, one call. Stage 1 is photo technique and is always shown. Only a photo whose
    technique score (mean of the six criteria, 1-10) is at least `QUALITY_GATE` (6.0) gets
    stage 2: appearance feedback, the AI impression band and roast. Below the gate, stage 2
    output is discarded and never returned or stored; the user is asked to retake the photo.
  - Appearance feedback is constructive: strengths, what flatters the person in photos, and
    practical tips. Never "flaws". No cosmetic surgery, filler, medical or diet advice, and no
    comments on race, ethnicity, body weight or age.
  - The AI impression is one of four bands, with no decimals or percentiles. It stays hidden
    until the user asks to see it and is labelled "for fun, not an objective rating".
  - Users may analyse only their own face. They confirm "this is me and I'm 18+" on every
    upload. Photos with more than one person, or where the person may be under 18, get a
    neutral "can't analyse this photo" message and no score. Adulthood comes from the user's
    statement and is never inferred from appearance; the model's judgement can only refuse.
  - Optional roast mode (off by default, never on a user's first check) jokes only about the
    photo and situation: lighting, angle, blur, background, timing, styling choices. Never
    the body, skin, weight, facial features, age, race, gender, disability or health. Vibe
    comparisons are archetypes chosen from a fixed list, never named real people, and never
    claim to identify anyone. If a joke cannot meet these limits, it is skipped.
  - Quota: free checks at signup and weekly, then Credits from the existing ledger. Charge
    only for a successful result (a debit, then a compensating refund if the provider fails).
    A global daily spend cap stays in force.
- Photo check entrances (owner request 2026-12-24; see docs/photo-models.md). Gemini and
  Auvylen V1 are separate, clearly labelled entrances with their own consent and switch. The
  user first states that they are 18 or older. Gemini then screens every V1 photo with the photo
  check's refusals and quality gate, and only photos it does not refuse reach our model. Without
  a complete screening nothing is scored. Gemini's answer may only refuse; it never confirms an
  age, and its scores and comments are never shown, stored or mixed into the V1 score.
- Every future execution must use the registry policy gate; new engines require explicit
  provenance and licensing review. A commercial flag is not a substitute for evidence.

## Future invariants

Every future scoring result must preserve engine/model version, calibration version
where applicable, raw score, normalized/display score and timestamp. Capture licensing
and provenance evidence independently of presentation code.

Future financial mutations must be transactional, idempotent and auditable. Authorization
must be enforced on the server. Retention and access controls must precede real uploads.

## Working practice

For Next.js changes, consult the documentation bundled with the installed version in
`node_modules/next/dist/docs` and heed deprecations. Framework-generated agent files are
disabled so these repository-wide engineering rules remain intentionally maintained.

Prefer small reviewable changes, explicit interfaces, documented migrations and automated
tests. Do not perform giant rewrites without a documented engineering reason. Do not
suppress errors merely to pass checks. Update both Python and TypeScript contracts when
wire responses change. Keep future architecture labelled as unimplemented.

Run `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`,
`npm test`, `npm run lint`, `npm run typecheck`, and `npm run build` for relevant changes.
With Compose running, also run `uv run pytest --integration`, migrations and `alembic check`
using the commands in README, in the remote development environment. Report unavailable
infrastructure honestly; skips are not successful integration checks. Do not start local
persistent services or heavy builds/tests. Do not proceed to a later phase or public deployment automatically.

Production deployment uses provider-neutral Compose and Caddy. Only the proxy publishes
ports. Keep PostgreSQL and Redis internal, authorize the serialized cloud migration gate explicitly, and back up before schema
changes. Never use the local TLS override or staging mock flow as a public deployment.
Production images must exclude env files and dev tools; application containers run non-root.

Payment-event processing exclusively owns payment success and the PAID transition.
Keep prices in integer minor units, loaded from the backend product record. Lock orders
for financial mutations; use durable unique keys and transactions for event idempotency.
Commit payment confirmation before scoring. Mock commercial routes must stay disabled
in production. First-party accounts are authorized. Phase 4B authorizes private adult-image
ingestion, annotations and real custom models only after consent, ownership, decoding,
retention and resource safeguards are implemented. Real payment integrations remain excluded,
except Stripe Checkout **test mode** for Credit packs (co-lead decision 2026-12-19, see
docs/stripe-checkout.md). Live keys and live-mode events stay refused until the owner records
a decision to go live; only the verified Stripe webhook may mark a purchase PAID.

Credit history is append-only. Lock wallets for every financial mutation, derive balance
from ledger history, and use compensating entries for corrections/refunds. Keep refund
and analysis request keys durable. Never directly edit cached balances through operator tools.
Redemption codes use HMAC lookup with the protected pepper; never store/log plaintext
codes or session tokens. Plaintext exports belong only in gitignored exports/ and must
also be excluded from Docker builds. Operators must protect exports and back up the pepper.
Require account ownership, exact Origin and CSRF validation for account mutations.

Research execution requires explicit RESEARCH_MODE and an operator-granted user access record
for standard users; the unique database-backed Owner receives permanent research entitlement
through `entitlements.py`. Future product features must integrate with this central policy
without bypassing registry licensing, availability, private ownership or resource safeguards.
Owner administration requires explicit server-side authorization and recent authentication;
mutations must commit their append-only audit records with financial/state changes.
Research jobs never mutate Credits. Durable jobs are owned by PostgreSQL; workers execute
outside HTTP requests, fence stale completions, and enforce bounded retries. At the Phase
4A baseline, no training algorithm or real inference is implemented. Private upload/model
volumes never belong in web/proxy containers. Do not enable image ingestion or long-running
training until consent, decoding limits, retention, lease renewal, cancellation and reviewed
implementations exist. Custom labels come from the user, never third-party predictions.
Keep subject identities grouped across validation splits and report measured limitations.
