# Phase 7A rollout: consented 1-5 rating collection for the aesthetic model

Prepared 2026-12-01. **Preparation only.** Nothing here enables collection, recruits anyone
or trains a model. Real collection stays **NO-GO** until every item in
[Before real collection](#before-real-collection) is done and the Owner explicitly
authorizes it. The operator steps are in [vps-ops-checklist.md](vps-ops-checklist.md).

Goal: collect Auvylen's own consented adult portraits and independent 1-5 ratings, export
them as `labels.csv` + `plan.json`, and train the Phase 6 rating-distribution model
(`aesthetic_train`) behind the consumer 1-10 score. The model remains disabled until a
checkpoint passes `release_failures()` and the Owner approves pinning it
([aesthetic-scoring.md](../aesthetic-scoring.md)).

## What this change adds

| Piece | Where | Notes |
| --- | --- | --- |
| Consent text, English + Simplified Chinese | [consent.md](consent.md), `apps/web/src/lib/study-consent.ts` | Commercial scoring use, adults with documented age, withdrawal/deletion, retention. Sample with `[PLACEHOLDERS]`; the API refuses to publish a real study's consent until they are filled. |
| 1-5 rater flow | `/research/studies` rater panel | 1 much less attractive than average, 3 about average, 5 much more attractive than average. Random order, one portrait at a time, skip allowed, own photos excluded, no model or peer scores shown, 2-second minimum view, blind repeats for consistency (never exported). |
| Several raters per photo | `STUDY_EXPORT_MIN_RATERS` (default **5**, floor 3) | Export and holdout seal include only portraits with at least this many independent primary ratings. Assignment already serves the least-rated portraits first. |
| `labels.csv` | Every new development export | `image,subject_id,votes_1,...,votes_5`: integer counts of real primary ratings. Never derived from a mean; never rescaled. An export refuses any stored rating outside 1-5. |
| `plan.json` | Written by the operator CLI when materializing | Matches `DatasetEvidence`. See [Export and training handoff](#export-and-training-handoff). |
| Compose wiring | `docker-compose.prod.yml` | `STUDY_COLLECTION_ENABLED`, `STUDY_REAL_COLLECTION_ENABLED`, `STUDY_COLLECTION_REVIEW_REFERENCE` and `STUDY_EXPORT_MIN_RATERS` now reach the containers (before this change they did not). All default off/empty. |

No database migration is added. The existing `0011_collection_studies` column constraint
allows 1-7, a superset of 1-5. The API now accepts only 1-5. Old fixture studies that
recorded 6 or 7 cannot be exported (`study_export_scale_mismatch`); start a new study
instead.

## Collection target

`release_failures()` needs at least 10 test subjects, at least 30 test images and a
calibrated interval. Calibration needs **at least 9 independent calibration subjects**. The trainer
splits *people*, not photos: 20% test, 20% validation, and half of the validation people
are reserved for calibration. Running the real split code on synthetic data gives:

| Eligible people x photos each | Test people | Test images | Calibration people | Passes size gates? |
| --- | ---: | ---: | ---: | --- |
| 60 x 3 | 12 | 36 | 6 | **No** (`uncalibrated`) |
| 60 x 2 | 12 | 24 | 6 | **No** (`too_few_test_images`, `uncalibrated`) |
| 82 x 3 | 16 | 48 | 8 | **No** (`uncalibrated`) |
| 83 x 2 | 17 | 34 | 9 | Yes, minimum |
| **85 x 3** | **17** | **51** | **9** | **Yes: target** |
| 100 x 3 | 20 | 60 | 10 | Yes |

**60 people is not enough**, even at 3 photos each: only 6 calibration people. The minimum is
83 eligible people. Target:

- **85 eligible contributors with 3 approved photos each (255 photos)**. "Eligible" means
  staff-verified, still active, and each photo has at least `STUDY_EXPORT_MIN_RATERS`
  ratings at export time. To absorb withdrawals, rejected photos and no-shows,
  **recruit about 100 contributors**.
- **8 independent primary ratings per photo** (export minimum 5): about 2,040 ratings. With
  **at least 25 verified raters**, that is about 80 ratings each, roughly 30-40 minutes
  per rater including the blind repeats. Contributors may also join as raters, because their own photos are
  excluded. More raters per photo give a better vote distribution; 30 is the per-photo cap.
- Collect the 3 photos per person with **variation** (frontal/diffuse, a turned pose, a
  different light), declared by the contributor, not inferred.
- Set `STUDY_MAX_PHOTOS=320` (global active-photo cap; default 200 is too low for 255 plus
  pending/rejected uploads).
- Use study retention **90 days** (the maximum). Plan collection, rating, export and training
  inside that window: portraits are purged 90 days after upload.

Passing the size gates is necessary, not sufficient. The checkpoint must also beat the
mean baselines and reach Spearman >= 0.3 on the test people; no sample size guarantees
that. These internal splits are development diagnostics, not an independent external
evaluation (see [README.md](README.md#holdout-isolation-and-its-limits)).

## Rater flow (implemented)

1. A rater accepts the consent (role `rater`) with an invitation code and presents their
   receipt code through the private verification procedure. Staff record an opaque
   reference after checking adult age and independence (one person, one account).
2. "Get a portrait to rate" leases one portrait for 15 minutes: the least-rated approved
   portrait the rater has not rated and did not contribute.
3. After at least 2 seconds on screen, the rater picks 1-5 or skips. A rater gets one
   primary vote per portrait; every five primary votes, a blind repeat checks consistency.
4. Staff review repeat-consistency summaries manually. Unusual taste is never an automatic
   exclusion.

## Export and training handoff

1. Owner closes the development study and creates an export (browser). The archive holds
   `labels.csv`, `means.csv`, `annotations.csv`, consent texts and receipts, but no portraits.
2. On the VPS, the operator CLI checks live revocation, copies verified portraits into a new
   0700 directory and writes `plan.json`:

   ```sh
   python -m aevyra_api.studies.exports --export-id EXPORT_UUID \
     --output /var/lib/auvylen/training-runs/RUN_NAME \
     --reviewer owner \
     --commercial-consent-sha256 CONSENT_SHA256   # repeat once per consent version
   ```

   - `plan.json` sets `commercial_use_permitted: true` **only** if the operator lists every
     consent version in the export, each confirmed to grant commercial use. Otherwise it
     stays `false` and the release gate reports `commercial_use_not_permitted`.
   - `adult_age_verification: "documented"` is written for real studies; the CLI refuses if any exported
     contributor is no longer verified and active.
   - `authorization_reference` defaults to `STUDY_COLLECTION_REVIEW_REFERENCE`.
   - Fixture studies get `synthetic: true` and can never be marked commercial.

3. Train on the same server, then delete the training copy (commands in the ops checklist):

   ```sh
   python -m aevyra_inference.aesthetic_train \
     --labels RUN/labels.csv --images RUN --plan RUN/plan.json \
     --model-version VERSION --model-root /var/lib/auvylen/models --min-votes 5
   ```

## Memory and storage budget (4 GB VPS)

- No new service and no new dependency. The collection path loads no model. Uploads still decode
  at most two images at a time in the API (512m limit).
- Export ZIPs hold metadata only (64 MiB cap). Materialization copies one portrait at a time.
- Run materialization and training with `dc run --rm` on the `api` image, so the 512m
  `mem_limit` applies. Training 255 images through MobileNet peaks at about 370 MiB (see
  [memory-budget.md](../memory-budget.md)). Stop the worker during the run so two ONNX
  processes never overlap, and watch `docker stats`.
- Disk: 320 photos at no more than 4 MiB each is at most about 1.3 GB, usually much less. Daily encrypted
  backups each contain all portraits and are kept 14 days (`BACKUP_RETENTION_DAYS`), so
  allow up to about 14 times the uploads directory. Check `df -h` before opening.
  Training copies live under `/var/lib/auvylen/training-runs`, which the backup script
  does not archive. Delete them after training.

## Before real collection

Code and process items that must change or be decided first. Each is a release blocker.

1. **Repository visibility.** `opsevener-cmd/auvylen` is **public**. Consent drafts, review
   references, export formats and ops runbooks are readable by anyone, and so are the
   VPS address and domain already in `docs/vps-restore.md`. Make the repository private, or keep
   anything study-specific (filled consent, contacts, review notes, recruitment material,
   copy register) out of it. Never put participant data, consent records, exports, backups
   or weights in Git, PRs, issues or Actions artifacts.
2. **Legal review of the consent** for every participant jurisdiction (UK GDPR/EU GDPR,
   PIPL for mainland Chinese participants: facial images are sensitive personal
   information, separate consent, cross-border transfer). Fill every placeholder,
   including the operator legal name, removal contact, host and location, retention, data
   protection authority and compensation.
3. **Age documentation procedure.** Decide how staff see an age document (for example a short
   video call) without storing it, and what opaque reference they record. Age is never
   inferred from faces.
4. **Commercial model licensing.** `engine_metadata()` hard-codes
   `commercial_allowed=false`, and the extractor is labelled research-only. The MobileNetV3
   weights are Apache-2.0, but they were trained on ImageNet-1k, whose image terms are
   research-only; get a documented decision on commercial use of the frozen extractor
   before selling scores. A consented dataset does not settle this.
5. **Policy wording.** [README.md](README.md) and `AGENTS.md` describe study data and
   custom models as non-commercial. Once the Owner authorizes commercial collection, update
   them in a reviewed change so policy matches the consent.
6. **Withdrawal after training.** The consent promises that a released model trained on a withdrawn
   person is taken out of use within N days. Decide N, keep a model-lineage and copy
   register, and accept that replacing the model needs data still within retention.
7. **Backups.** Daily archives hold portraits for 14 days and must be copied off-host
   encrypted (public-key GPG recommended). State the same period in the consent; record
   deletions so a restore replays withdrawals before serving.
8. **Recruitment and invitations.** The app sends nothing. Decide the channel, keep
   invitation codes private (never in URLs or public posts), and keep the contact list out of the app and the repository.
9. **Independent holdout.** Optional for the first model, but a credible accuracy claim
   needs a separately governed holdout study with an independent custodian.
10. **Fixture run passed** on the VPS with `STUDY_REAL_COLLECTION_ENABLED=false`, and
    login/Credits/photo-check regressions verified afterwards.
