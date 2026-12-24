# V2 independent holdout campaign: operator and custodian runbook

Prepared 2026-12-23. **Preparation only.** Nothing here enables collection, recruits anyone,
evaluates a model or turns on production scoring. Real collection stays **NO-GO** until
[Before you start](#before-you-start) is complete and the Owner authorizes it in writing.

**Target:** at least **30 different adults**, each with at least one approved portrait that has
**5 independent primary human ratings**. That is 150 ratings for 30 portraits. Recruit about
36 contributors to allow for withdrawals and rejected photos.

A 30-person holdout is a first independent check. It does **not** meet release gate S1 in the
[scoring milestone](../native-aesthetic/scoring-milestone/README.md), which asks for 200 people
and 30 raters per photo. No release gate is changed by this campaign.

## What is still missing

The [sealed evaluator](sealed-holdout-evaluation.md) reads a sealed holdout once and returns
aggregate numbers only. The whole path has been
[rehearsed with generated data](holdout-rehearsal-report.md). Still missing:

- **A real candidate model**, frozen before the first portrait, with reviewed permissions.
- **A rehearsal of the real DINOv2 extractor** on a machine like the server, with generated images.
- **The separate evaluation review.** `STUDY_HOLDOUT_REAL_EVALUATION_ENABLED` stays `false` until then.

Portraits are deleted at most 90 days after upload, and any deletion breaks the seal for good.
Do not collect real portraits until all three are ready.

## Who does what

| Task | Owner | Custodian | Contributor / rater |
| --- | --- | --- | --- |
| Create the study, publish consent, open, pause, close | Yes | No | No |
| Check age and independence, verify participants | No | Yes | No |
| See or review portraits | No | Yes | Contributors: their own. Raters: one at a time |
| See progress counts | Yes | Yes | No |
| See repeat-check quality and the study audit | No | Yes | No |
| Register the evaluation plan, before the first portrait | No | Yes | No |
| Seal the holdout | No | Yes | No |
| Approve the one evaluation | No | Yes | No |
| See the aggregate report in the study audit | No | Yes | No |
| Withdraw and delete their own data | - | Yes | Yes |

The custodian must be a different person from the Owner, must not develop the model, and cannot
contribute or rate in the same study. This separation is enforced by the application. It does
not stop someone with root or database access on the server, so the custodian should agree in
writing who has that access.

## Before you start

- [ ] The three missing items above are done, and the evaluation setting is on with its review
  reference. Real collection cannot open without a registered plan, and a plan cannot be
  registered while this setting is off.
- [ ] The development data, training procedure and candidate model are frozen and recorded.
- [ ] Every item in [rollout.md](rollout.md#before-real-collection) is done, including legal
  review for each country where participants live.
- [ ] The final consent is based on [holdout-consent.md](holdout-consent.md), with every
  bracket filled in. Its retention days match the study setting.
- [ ] The custodian has an Auvylen account that has never joined a development study.
- [ ] The Owner and custodian have agreed one rule for verification references (next section).
- [ ] `STUDY_EXPORT_MIN_RATERS` is 5 or more. A real holdout uses at least 5 even if this is lower.
- [ ] `STUDY_MAX_PHOTOS` has room. It is one limit across **all** studies, including development.
- [ ] The fixture rehearsal below has passed on the release you will use.

## Keeping development and holdout people apart

The application enforces the following:

- An account can belong to development or to holdout, never both, even after withdrawal.
- The same verification reference cannot be used for two accounts in any study.
- The same photo (identical pixels) cannot be uploaded twice in any study.
- Holdout contributors and raters must state that they had no part in an earlier study. The
  statement is recorded in the study audit. Earlier receipts are not changed.

It **cannot** detect these cases, so the custodian must ask:

- **Someone pictured in an earlier study who had no account.** Some development portraits were
  uploaded by another person, so the people in them are unknown to the system.
- **One person with two accounts and two different references.**
- **An edited or different photo of the same person.**

If the answer is yes or unclear, do not verify the person.

**Verification references.** Use one private rule for all studies, so that the same person
always gets the same reference. For example, keep one private register that gives each checked
person a random code such as `p-7f3k9q`. Before giving out a new code, look the person up. The
register stays outside this server and this public repository. Never use a name, email, phone
number, document number or anything derived from them as the reference.

## Rehearsal with fixtures

Use generated pictures or photos of objects only, never people. Follow the setup in
[vps-ops-checklist.md](vps-ops-checklist.md#5-fixture-run-no-real-people), with
`STUDY_REAL_COLLECTION_ENABLED=false`. Use new disposable accounts, because an account that joins a
holdout can never join a development study.

1. Owner: create an **Independent holdout** study with the custodian's account ID (`usr_...`).
   Leave "Approved real collection" unticked.
2. Owner: publish the consent.
3. Custodian: open the study and accept the consent. The Owner cannot open collection before this.
4. Owner: open collection. On the live server, fixture studies cannot register a plan, so the
   rehearsal there ends at the seal. The evaluation is rehearsed in development only.
5. One contributor and three raters join. Confirm that the "earlier study" box is required.
6. Custodian: verify each one by receipt code, then approve the portrait.
7. Raters: rate it. Check that the progress panel changes from 0 to 1 person.
8. Owner: close collection. Custodian: seal.
9. Contributor: withdraw. Confirm that both Owner and custodian now see that the seal is broken.

Fixture holdouts may be sealed below the target. Real ones may not.

## Running the campaign

**Owner, once:** back up, turn on real collection with the review reference (checklist section
6), create the holdout with "Approved real collection" ticked, and set portrait retention. The
default is 30 days; the maximum is 90. It cannot be changed after creation. Publish the reviewed
consent and wait for the custodian to accept. The custodian checks the private plan and registers
its two fingerprints under **Sealed evaluation**. Then open collection.

**Participants:** sign in, open **Human rating studies**, read the consent, accept it and send the
custodian their receipt code. The application sends no messages. After verification,
contributors upload one to three portraits and raters start rating. A contributor may also
rate; their own portraits are never shown to them.

**Custodian, every day:**

1. Read "Your next step as custodian" at the top of the study.
2. Paste each receipt code into **Find a receipt code**. Check age, consent, independence and
   ownership of the photos, then enter the reference. Participants still waiting are listed first.
3. Review waiting portraits, also listed first. Each card shows the contributor's receipt code,
   so you can match the picture to the person you verified. Never judge age from appearance.
4. Look at the progress panel. "Ratings still needed" is the number missing from approved
   portraits. Portraits with the fewest ratings are given out first.
5. Note the date on which the first portrait is deleted. The evaluation must finish before it.

**What progress counts:** only verified, active people, approved portraits that have not expired,
and saved primary ratings. Skips, repeat checks and suspended raters are left out. This is the
same rule that sealing uses. Closed or disabled accounts and portraits under an earlier consent
are left out too. Scores and averages are never shown, so watching progress reveals nothing
about results. Do not stop early or extend collection because of rating values.

**If the consent changes:** collection pauses and unfinished assignments are cancelled. The Owner
reopens collection, and each participant is asked to accept the new version in the same role. Old
receipts stay. **Portraits and ratings collected under the old version stop counting**, because
the evaluator accepts only the current consent. Each contributor must delete the old portrait
and upload again, and it must be rated again. So settle the consent before the first portrait.

## Closing and sealing

1. The panel shows 30 of 30 or more. Keep a few extra people if you can: after sealing, one
   withdrawal or expiry breaks the seal.
2. Custodian: tell the Owner to close collection. Check repeat-check quality. Unusual taste is
   not a reason to remove a rater; suspend someone only for a documented reason.
3. Custodian: press **Seal closed holdout**. This is permanent. A real holdout below 30 people
   with 5 ratings each is refused; ask the Owner to reopen collection instead.
4. Custodian: store the seal value and date somewhere outside this server. Give the Owner the seal
   value only.

## Approving the evaluation

1. Operator: run `--readiness-only` before requesting custody approval. It checks the pinned plan,
   candidate and extractor with generated pixels and without accessing the holdout.
   [Evaluator commands](sealed-holdout-evaluation.md#operator-interface)
2. Custodian: check the consent and independence evidence, then approve under **Sealed evaluation**.
   The approval ends within 24 hours and cannot extend portrait retention.
3. Operator: run authorized preflight, then the single evaluation. If the approval expires before
   an attempt starts, the custodian can sign in freshly and renew it for the same plan, candidate,
   seal and consent. The panel shows the latest expiry and the custodian can trace the new approval
   to its predecessor in the audit. A broken seal or any attempted evaluation blocks renewal.
4. Custodian: read the aggregate report in the study audit. It never authorizes a release.

## Withdrawal and problems

| Situation | What to do |
| --- | --- |
| Someone wants to leave | They press "Withdraw and delete my study data". This works even when collection is off, closed or sealed. |
| Seal shown as no longer valid | A person withdrew, a portrait expired, or an account was closed after sealing. Do not evaluate. The study cannot be resealed; plan a new one. |
| Custodian is unavailable or withdraws | The Owner pauses collection. Custody cannot be transferred, so a new study is needed. |
| "Already linked to another person" | The reference was used before. Look the person up in the register; do not invent a new code to get past the message. |
| Photo or study limit reached | Check `STUDY_MAX_PHOTOS`, and that the worker is finishing deletions. |
| Suspected privacy incident | The Owner pauses collection and turns off `STUDY_REAL_COLLECTION_ENABLED`. Withdrawal still works. |

Never put receipt codes, references, the register, portraits or ratings in Git, pull requests,
issues, chat or screenshots. **This repository is public.**

## Deploying this change

There is no database migration. The two evaluation settings are off by default. Existing consent
versions and receipts are unchanged. Stricter rules from now on:

- Holdout contributors and raters must confirm independence when they accept a consent.
- A real holdout cannot open without a registered evaluation plan. One that already has
  portraits but no plan can never be reopened or sealed; it could never have been evaluated.
- A real holdout cannot be sealed below the target, and no holdout above 300 portraits.
- Holdout progress and sealing count only the current consent version and open accounts.

Deploy with the normal steps in the
[operator checklist](vps-ops-checklist.md#3-deploy-the-reviewed-release-and-migration-0011-maintenance-window).
Rolling back needs only the previous image tag.
