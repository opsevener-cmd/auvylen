# V2 holdout rehearsal: operational readiness report

Rehearsed 2026-12-24 on PR #49 and PR #50 combined, plus the fixes listed here.

**Decision: the workflow is ready for a fixture rehearsal on the server. It is NOT ready for real
participants.** See [Before real collection](#before-real-collection).

Only simulated accounts and generated noise images were used, in temporary databases. No model
was trained or changed: the "candidate" is a hand-written function that always answers 3. The
numbers below test the workflow and say nothing about model quality.

## What was rehearsed

| Step | Result |
| --- | --- |
| Full campaign: 30 contributors, 5 raters, 150 primary ratings, through the real API | Pass, on SQLite and PostgreSQL |
| Consent: every box and the independence statement required; stale text refused; receipts kept | Pass |
| Verification: nothing works before it; duplicate or changed identity and repeated pictures refused | Pass |
| Assignments: five different raters per portrait, never one's own, no identity shown, closed at collection end | Pass |
| Custodian controls: Owner, contributor, rater and outsider refused for review, portraits, audit, quality, plan, approval and seal | Pass |
| Seal: only when closed, only once, no changes afterwards | Pass |
| Evaluation: refused without approval; runs once; a repeat returns the same report; aggregate only | Pass |
| Retention expiry: portrait unreadable at once, evaluation refused, file and scores deleted by the worker, seal broken | Pass |
| Withdrawal of a contributor, rater or custodian after sealing, with collection switched off | Pass, evaluation refused |
| Custodian, Owner and participant pages in a browser, at phone size, English and Chinese | Pass, up to approval |

Evidence: `services/api/tests/test_holdout_rehearsal.py`, `test_holdout_evaluation.py` and
`apps/web/e2e/studies.spec.ts`. The tests move the clock for retention and, in the API tests, for
the two-second viewing time. The browser test waits the real two seconds.

## Problems found and fixed

A seal is permanent. The first four problems each let a custodian seal a holdout that the evaluator
would always refuse, wasting the whole campaign.

1. **No evaluation plan.** The plan must exist before the first portrait, but nothing said so.
   A real holdout now cannot open without one.
2. **Consent changed during collection.** Portraits under the old version were still counted and
   sealed. They now stop counting, raters are not given them, and the publish form warns first.
3. **Disabled or erased accounts** were still counted. They are now left out.
4. **More than 300 portraits** could be sealed. The seal is now refused above the evaluator's limit.
5. **The development and test proxy blocked both custodian evaluation requests.** The live site
   was not affected, because Caddy sends `/api` straight to the API. They are now allowed and have a form, with English and Chinese text.
6. **A seal could look valid when it was not**, for example between expiry and cleanup. The page
   now checks the seal against the current data.

Limits are now defined once and shared by collection and evaluation.

## Known limits, not changed here

- The original rehearsal required approval before technical checks and had no renewal path.
  The consolidated workflow adds a generated-image readiness check before approval and auditable
  renewal of expired approvals for an unchanged holdout before any attempt is claimed.
- **A crash after the evaluation starts is final.** This is deliberate, to prevent repeated tries.
- **The evaluator reports only an error type**, which protects privacy but makes faults hard to find.
- **The audit page shows the latest 100 entries.** A full campaign creates several hundred, so
  the plan and early consent entries scroll out of view. They are still stored.
- **Server administrators can bypass the custodian.** This needs a written agreement, not code.
- **People pictured in earlier uploads by someone else** cannot be detected. The custodian must ask.

## Before real collection

- [ ] PRs #49 and #50 and this one are reviewed, merged and deployed.
- [ ] The fixture rehearsal in the [runbook](holdout-campaign.md#rehearsal-with-fixtures) passes on the server.
- [ ] The operator verifies technical readiness before requesting approval.
- [ ] A real candidate and its plan are frozen, with permissions reviewed.
- [ ] The real DINOv2 extractor is rehearsed with generated images on comparable hardware. This
  rehearsal used only the built-in colour and texture features.
- [ ] An independent custodian is named, and legal review of the consent is complete.
- [ ] The Owner authorizes collection and the separate evaluation setting in writing.

Thirty people is an exploratory check. It does not meet release gate S1 (200 people, 30 raters per
photo), and every report states `release_eligible: false`.
