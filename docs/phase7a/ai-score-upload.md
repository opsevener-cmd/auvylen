# AI score upload and VPS update

The **Upload AI scores** panel at `/research/studies` is available to a recently
authenticated Owner on a development study. It accepts scores for portraits that the
study has already collected and approved. Use the private photo inventory to find
their photo IDs and the SHA-256 of the consent version recorded at upload.

For real studies, review the actual consent version for each portrait, the scoring
process and provider, and the rights for pairing the resulting annotations with the
historical human ratings. Record the review in your private records and enter an opaque
reference in the portal. An earlier consent version can be used when its terms and
applicable rights cover the intended use. Publishing a new version has no retroactive
effect. The sample consent prohibits sending portraits to third-party AI providers.
Use a scoring process permitted by the recorded terms. Run the initial smoke check
with authorized fixture portraits.

## Prepare and import a batch

Select the study and choose **Download private photo inventory**. The JSON inventory
contains photo IDs and consent hashes. View individual portraits using the study's
existing **Private portrait review**. Use the inventory IDs in a separate score file with
one JSON array of 1–250 rows. A score is an integer from 1 (lowest) to 5 (highest).

```json
[
  {
    "photo_id": "00000000-0000-4000-8000-000000000001",
    "rater_id": "agent-1",
    "model_version": "example-model-2026-12",
    "protocol_version": "portrait-rubric-v1",
    "score": 4
  }
]
```

Use the actual model and protocol versions. Give each separate rating run a stable,
opaque rater ID such as `agent-1`, `agent-2`, or `agent-3` for three separately produced
scores per portrait. Keep human ratings and other agents' outputs out of those runs if
you want independent judgments. The importer checks unique photo/rater pairs. It
cannot verify how those runs were produced. Each photo can store up to 30 AI scores.

Upload the score file, enter the reviewed consent hashes and review reference, and
confirm rights. A batch is atomic. Retrying the same data keeps one row per photo/rater
pair. A changed score or changed provenance for a saved pair produces a batch conflict.
If a scored portrait is rejected, deleted, withdrawn or expires, its stored AI scores
are erased with it. Keep the inventory, batch files and review references private.

## Export paired scores

Close the development study, select **Include a research CSV with human and AI scores
labelled by source**, and create a private development export. The study's existing
minimum of eligible human raters determines which photos enter the archive. The
manifest covers `mixed-annotations.csv`, where `source` is `human` or `ai`. Every row
references `images/<photo-id>.jpg`. AI rows carry the rater ID, model and protocol
versions, review reference, score and import time.

The browser archive contains the labels and image inventory. Use the existing
[private materializer](README.md#export-and-native-training-handoff) to obtain the
verified portraits and CSV together on the VPS. Treat the mixed CSV as development
research. The existing training pipeline reads human votes from `labels.csv` and
human means from `means.csv`. AI imports with new rows revoke existing snapshots, so
create a new export after changing the data.

## Update the VPS

Use a maintenance window and the reviewed commit from `main` after merging the PR.
In OrcaTerm, use the existing `/opt/auvylen-b` checkout and the same Compose project as
the live site. Run these checks first, then take and verify the encrypted off-host
backup in the [VPS backup procedure](vps-ops-checklist.md#2-external-encrypted-backup-always-before-any-change).

```bash
cd /opt/auvylen-b
export COMPOSE_PROJECT_NAME=auvylen-b
dc() { docker compose --env-file .env.production -p auvylen-b -f docker-compose.prod.yml --profile research "$@"; }
dc ps
git status --short
git rev-parse HEAD
grep '^IMAGE_TAG=' .env.production
```

Record the current commit and image tag for rollback. Resolve any tracked local
changes before checkout. In the same shell, replace `REVIEWED_COMMIT` with the actual
merge commit SHA and run this block. The subshell stops at the first failing command.

```bash
(
  set -e
  git fetch origin main
  git checkout --detach REVIEWED_COMMIT
  image_tag=$(git rev-parse --short=12 HEAD)
  if grep -q '^IMAGE_TAG=' .env.production; then
    sed -i "s/^IMAGE_TAG=.*/IMAGE_TAG=$image_tag/" .env.production
  else
    printf '\nIMAGE_TAG=%s\n' "$image_tag" >> .env.production
  fi
  dc config --quiet
  dc build --pull
  dc stop proxy web api worker
  dc run --rm --no-deps api alembic -c services/api/alembic.ini upgrade head
  dc run --rm --no-deps api alembic -c services/api/alembic.ini current
  dc run --rm --no-deps api alembic -c services/api/alembic.ini check
  dc up -d --wait
  dc ps
  curl -fsS https://auvylen.duckdns.org/ready
)
```

Expect Alembic to report the reviewed release’s revision as `(head)` and no
pending schema operations. The original AI score upload migration is
`0015_study_ai_annotations`. A new deployment defaults the portal to off. When the study's existing
collection settings are active, enable the portal by setting
`STUDY_AI_IMPORT_ENABLED=true` in `.env.production` and applying:

```bash
dc up -d --wait --no-deps api
curl -fsS https://auvylen.duckdns.org/ready
```

Sign in as Owner, open `/research/studies`, and select a development study. Verify the
private inventory and run a fixture batch and mixed export. If the portal needs to be
paused, set `STUDY_AI_IMPORT_ENABLED=false` and apply the API command again. Migration
0015 is additive and keeps erasing AI scores on photo removal even if you roll back
the application to the preceding release. Keep the migration applied on that code
rollback and use the recorded commit and image tag.
