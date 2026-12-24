# Phase 7A VPS operator checklist (iPad / OrcaTerm)

For the Owner-operator, run **as root** on the production VPS. Every command uses plain ASCII
quotes so it can be pasted from an iPad into OrcaTerm. Tick each box in order; stop at the
first failure and leave real collection off. Background: [rollout.md](rollout.md).

Never paste passwords, passphrases, invitation codes, participant details or export IDs
into chat, Git, issues or screenshots. Keep this checklist's filled-in values (review
reference, consent hashes, export IDs) in your password manager or private notes, not in
the repository: **the repository is public**.

## 0. Every new OrcaTerm session

```bash
export APP_DIR=/opt/auvylen-b
export COMPOSE_PROJECT_NAME=auvylen-b
cd "$APP_DIR"
dc() { docker compose --env-file .env.production -p auvylen-b -f docker-compose.prod.yml --profile research "$@"; }
setenv() { grep -q "^$1=" .env.production && sed -i "s|^$1=.*|$1=$2|" .env.production || echo "$1=$2" >> .env.production; chmod 600 .env.production; }
psqlq() { dc exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At'; }
studyflags() { dc exec -T api python -c "from aevyra_api.config import Settings as S; s=S(); print('collection', s.study_collection_enabled, 'real', s.study_real_collection_enabled, 'review_ref_set', bool(s.study_collection_review_reference), 'min_raters', s.study_export_min_raters, 'max_photos', s.study_max_photos, 'research', s.research_mode, 'pilot', s.public_pilot)"; }
```

- [ ] `dc ps` shows proxy, web, api, worker, postgres, redis running.

## 1. Before the maintenance window

- [ ] Record the release you can roll back to:

  ```bash
  git rev-parse HEAD | tee /root/auvylen-prev-commit
  grep '^IMAGE_TAG=' .env.production | tee /root/auvylen-prev-image-tag
  ```

- [ ] Room on disk and in memory (want at least 5 GB free on `/` and 1 GB available RAM):

  ```bash
  df -h / /var/lib/docker
  free -h
  docker stats --no-stream --format '{{.Name}} {{.MemUsage}}'
  ```

- [ ] Check the schema revision **before** deciding whether migration 0011 still needs to run:

  ```bash
  dc run --rm --no-deps api alembic -c services/api/alembic.ini current
  ```

  - `0013_photo_check_quota (head)`: **0011 is already applied**, because 0012/0013 (photo
    check) are built on it. Skip the migration in step 3; only verify the empty tables.
  - `0010_image_purpose`: 0011 has not run. Do step 3 in a maintenance window.
  - Anything else: stop and ask for a review.

## 2. External encrypted backup (always, before any change)

Public-key encryption is recommended: the VPS holds only the public key, so a server
compromise cannot read old backups. If you have not set one up, see
`docs/vps-restore.md`, section "Daily encrypted backups".

- [ ] Run a fresh backup (pauses API/worker for a few seconds):

  ```bash
  BACKUP_GPG_RECIPIENT=YOUR_KEY_FINGERPRINT scripts/backup-prod.sh
  # or, with the passphrase method:
  # BACKUP_PASSPHRASE_FILE=/root/.auvylen-backup-passphrase scripts/backup-prod.sh
  ls -lt /var/backups/auvylen | head -3
  export LATEST=$(ls -t /var/backups/auvylen/auvylen-*.tar.gz.gpg | head -1)
  (cd /var/backups/auvylen && sha256sum -c "$(basename "$LATEST").sha256")
  ```

- [ ] Copy it **off the server**. From an iPad the simplest route is `rclone` to object
  storage in a different provider account or region (configure once; `rclone config` is
  interactive and works in OrcaTerm):

  ```bash
  command -v rclone >/dev/null || apt-get install -y rclone
  rclone config            # once: create a remote named offsite
  rclone copy "$LATEST" offsite:auvylen-backups/
  rclone copy "$LATEST.sha256" offsite:auvylen-backups/
  rclone check /var/backups/auvylen offsite:auvylen-backups/ --one-way --include "$(basename "$LATEST")*"
  ```

- [ ] Prove the archive opens. With the passphrase method you can check on the VPS:

  ```bash
  gpg --batch --pinentry-mode loopback --passphrase-file /root/.auvylen-backup-passphrase --decrypt "$LATEST" | tar -tzf - | head
  ```

  With a public key, test-decrypt on the trusted machine that holds the private key.
  Expect `database.dump`, `private.tar`, `env`, `commit`.

## 3. Deploy the reviewed release and migration 0011 (maintenance window)

Announce a short outage. Use the reviewed, merged commit that contains this checklist.

- [ ] Build the release:

  ```bash
  git fetch origin
  git checkout --detach REVIEWED_COMMIT
  sed -i "s/^IMAGE_TAG=.*/IMAGE_TAG=$(git rev-parse --short=12 HEAD)/" .env.production
  dc config --quiet && echo "compose config ok"
  dc build --pull
  ```

- [ ] Confirm the study flags are still off **before** restarting. All three must be
  absent, `false` or empty:

  ```bash
  grep -E '^STUDY_' .env.production || echo "no STUDY_ lines (defaults: off)"
  ```

- [ ] Stop traffic and jobs, migrate, check, start:

  ```bash
  dc stop proxy web api worker
  dc run --rm --no-deps api alembic -c services/api/alembic.ini upgrade head
  dc run --rm --no-deps api alembic -c services/api/alembic.ini current
  dc run --rm --no-deps api alembic -c services/api/alembic.ini check
  dc up -d --wait
  ```

  `current` must end in `(head)`; `check` must print `No new upgrade operations detected.`
  `upgrade head` applies 0011 (and 0012/0013 if they were also missing); it never edits
  existing tables.

- [ ] The study tables exist and are empty (counts only):

  ```bash
  psqlq <<'SQL'
  SELECT 'studies=' || count(*) FROM collection_studies;
  SELECT 'photos=' || count(*) FROM collection_photos;
  SELECT 'outbox=' || count(*) FROM collection_garbage;
  SQL
  ```

## 4. Regression checks after the deploy

- [ ] Health and readiness:

  ```bash
  curl -fsS https://auvylen.duckdns.org/health && echo
  curl -fsS https://auvylen.duckdns.org/ready && echo
  studyflags   # expect: collection False real False review_ref_set False min_raters 5
  ```

- [ ] Worker healthy and no errors since the restart:

  ```bash
  dc ps worker
  dc logs --since 15m worker | grep -Ei 'error|study_erasure_retry|collection_garbage' || echo "worker clean"
  ```

- [ ] In Safari: sign in as Owner, open Account (Credits balance and history), the Owner
  dashboard, one personal research dataset (photos load), and run one photo check.
- [ ] Memory after the deploy: `docker stats --no-stream --format '{{.Name}} {{.MemUsage}}'; free -h`.
  No container should show `OOMKilled`:

  ```bash
  for c in $(dc ps -q); do docker inspect --format '{{.Name}} oom={{.State.OOMKilled}}' "$c"; done
  ```

## 5. Fixture run (no real people)

Fixture studies never become training data and need `RESEARCH_MODE=true`,
`PUBLIC_PILOT=false`. Use **photos of objects** (a mug, a plant, a wall; no people, no
screens with personal information), each different, JPEG/PNG of at least 224 px.

- [ ] Turn on fixture collection only, with a temporary 3-rater minimum:

  ```bash
  setenv STUDY_COLLECTION_ENABLED true
  setenv STUDY_REAL_COLLECTION_ENABLED false
  setenv STUDY_EXPORT_MIN_RATERS 3
  grep -E '^(RESEARCH_MODE|PUBLIC_PILOT)=' .env.production   # expect RESEARCH_MODE=true, no PUBLIC_PILOT=true
  dc up -d --wait api worker
  studyflags   # expect: collection True real False min_raters 3
  ```

- [ ] In Safari, as Owner at `/research/studies`: create a **development** study, leave
  "Approved real collection" unticked, publish the sample consent (bracketed placeholders
  are allowed only in fixtures), open collection.
- [ ] In four Safari private windows, register four disposable accounts (for example
  `fixture-c1`, `fixture-r1`, `fixture-r2`, `fixture-r3`). Each one picks the study from the list and
  accepts the consent: `fixture-c1` as contributor, the others as raters.
- [ ] As Owner, verify each with opaque references `fixture-ref-c1`, `fixture-ref-r1`, ...
- [ ] As `fixture-c1`, upload 2 object photos; as Owner, approve both.
- [ ] As each rater: get a portrait, wait 2 seconds, rate 1-5; repeat until none are left.
- [ ] As Owner: close the study and create the export. Find its ID (a UUID; also part of
  the downloaded file name) without printing anything else:

  ```bash
  psqlq <<'SQL'
  SELECT id, images, subjects FROM collection_exports WHERE status = 'ACTIVE' ORDER BY expires_at DESC LIMIT 3;
  SQL
  ```
- [ ] Materialize and check the training handoff (fixture: no commercial flag):

  ```bash
  export EXPORT_ID=PASTE_EXPORT_UUID
  dc run --rm --no-deps -T api python -m aevyra_api.studies.exports --export-id "$EXPORT_ID" --output /var/lib/auvylen/training-runs/fixture-1
  dc run --rm --no-deps -T api sh -c 'cd /var/lib/auvylen/training-runs/fixture-1 && ls && head -1 labels.csv && wc -l labels.csv'
  dc run --rm --no-deps -T api python -c "import sys; from pathlib import Path; from aevyra_inference.aesthetic_checkpoint import DatasetEvidence as D, rights_failures as r; e=D.model_validate_json(Path(sys.argv[1]).read_bytes()); print('synthetic', e.synthetic, 'commercial', e.commercial_use_permitted, 'rights', r(e))" /var/lib/auvylen/training-runs/fixture-1/plan.json
  ```

  Expect `image,subject_id,votes_1,votes_2,votes_3,votes_4,votes_5`, 3 lines (header + 2),
  and `synthetic True commercial False rights []`. Training is not run: fixtures are far
  below the trainer's 60-image minimum, and a synthetic checkpoint can never be released.

- [ ] Clean up the fixture data:

  ```bash
  dc run --rm --no-deps -T api rm -rf /var/lib/auvylen/training-runs/fixture-1
  ```

  Then sign in as each fixture account and use "Withdraw and delete my study data". As
  Owner, confirm nothing is left pending:

  ```bash
  sleep 120
  psqlq <<'SQL'
  SELECT 'active_members=' || count(*) FROM collection_members WHERE active;
  SELECT 'outbox=' || count(*) FROM collection_garbage;
  SQL
  ```

  `active_members=0` and `outbox=0` are required. A non-zero outbox that does not drain is an incident: check
  `dc logs --since 30m worker`.

- [ ] Turn fixture collection off again and restore the rater minimum:

  ```bash
  setenv STUDY_COLLECTION_ENABLED false
  setenv STUDY_EXPORT_MIN_RATERS 5
  dc up -d --wait api worker
  studyflags   # expect: collection False real False min_raters 5
  ```

## 6. Real collection: only after written authorization

Do **not** start this section until every item in rollout.md
[Before real collection](rollout.md#before-real-collection) is done and you have
recorded an opaque review reference such as `p7a-review-2026-12-15` (letters, digits and
dashes only; no names or emails).

- [ ] New backup as in step 2, copied off-host.
- [ ] Enable real collection:

  ```bash
  setenv STUDY_MAX_PHOTOS 320
  setenv STUDY_EXPORT_MIN_RATERS 5
  setenv STUDY_COLLECTION_REVIEW_REFERENCE p7a-review-YYYY-MM-DD
  setenv STUDY_COLLECTION_ENABLED true
  setenv STUDY_REAL_COLLECTION_ENABLED true
  dc up -d --wait api worker
  studyflags   # expect: collection True real True review_ref_set True min_raters 5 max_photos 320
  ```

  If the API fails to start, the settings check refused the combination (it needs
  `APP_ENV=production`, secure cookies and a non-empty reference). Set
  `STUDY_REAL_COLLECTION_ENABLED=false` and `dc up -d --wait api worker`.

- [ ] For an independent holdout, stop here and follow [holdout-campaign.md](holdout-campaign.md).
- [ ] As Owner: create a **development** study with "Approved real collection" ticked,
  retention 90 days. Publish the **reviewed** consent with every placeholder filled.
  Save its SHA-256 in your private notes.
- [ ] Daily while collecting: `df -h /`, `docker stats --no-stream`, worker log check
  from step 4, and the backup's off-host copy.

## 7. Export and training (after collection closes)

- [ ] Fresh backup copied off-host. Create the export in the browser and find its ID with
  the query from step 5. Stop the worker so two ONNX processes never overlap:
  `dc stop worker`.
- [ ] Materialize with your confirmation of each consent version that grants commercial
  use (repeat the flag per version; the export's `consents.json` lists them):

  ```bash
  export EXPORT_ID=PASTE_EXPORT_UUID
  export RUN=/var/lib/auvylen/training-runs/run-$(date -u +%Y%m%d)
  dc run --rm --no-deps -T api python -m aevyra_api.studies.exports --export-id "$EXPORT_ID" --output "$RUN" --reviewer owner --commercial-consent-sha256 PASTE_CONSENT_SHA256
  ```

- [ ] Train inside the 512m API limit, then remove the training copy and restart the worker:

  ```bash
  dc run --rm --no-deps -T api python -m aevyra_inference.aesthetic_train --labels "$RUN/labels.csv" --images "$RUN" --plan "$RUN/plan.json" --model-version aesthetic-YYYYMMDD --model-root /var/lib/auvylen/models --min-votes 5
  dc run --rm --no-deps -T api rm -rf "$RUN"
  dc start worker
  ```

  The command prints `release_gate` and `release_failures` only (no paths, IDs or votes).
  Do **not** set `AESTHETIC_SCORING_ENABLED` until the gate passes, the licensing items in
  rollout.md are resolved and the Owner approves pinning the manifest SHA-256.

## 8. Rollback

Pick the smallest step that solves the problem.

1. **Pause real collection now** (no restart of the database; withdrawal keeps working):

   ```bash
   setenv STUDY_REAL_COLLECTION_ENABLED false
   dc up -d --wait api worker
   studyflags
   ```

   Turn off `STUDY_COLLECTION_ENABLED` too if the study pages themselves must disappear.
   While any study data exists, **keep the worker running**: it purges expired portraits
   and retries deletions.

2. **Roll back the code** (this change adds no migration, so the previous release reads
   the same schema):

   ```bash
   dc stop proxy web api worker
   git checkout --detach "$(cat /root/auvylen-prev-commit)"
   sed -i "s/^IMAGE_TAG=.*/$(cat /root/auvylen-prev-image-tag)/" .env.production
   dc up -d --wait --no-build
   curl -fsS https://auvylen.duckdns.org/ready && echo
   ```

   If the previous image is gone, rebuild it with `dc build` first. An older release
   ignores the `STUDY_*` lines it does not know.

3. **Never downgrade migration 0011.** It refuses once a study exists (consent history is
   evidence), and 0012/0013 depend on it. Fix forward, or restore the step 2 backup into a
   **fresh, isolated** Compose project (`docs/cloud-backups.md`) and replay withdrawals
   before serving. Never run `docker compose down -v`: it deletes the database and private
   volumes.
