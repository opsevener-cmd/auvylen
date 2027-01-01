# V1.2 infrastructure validation and rollout

## Retention and registration

See the [VPS operations interface](vps-operations-interface.md) for the root-installed
SSH observation commands and the January 1 verification procedure.

The 31 December 2026 production audit recorded the following UTC schedule and state.

| Item | Last verified |
| --- | --- |
| V1.1 seal and review | End 1 January 2027 at 12:00. |
| Test1 participant sources | 90 matching files and 952 reviewed primary ratings. Scheduled expiry starts 1 January at 12:11:03 and ends 2 January at 12:40:09. |
| Test1 external sources | 107 approved records. Scheduled expiry on 17 January between 12:29:08 and 17:51:17. |
| V1.2 retained seal | Registered candidate digest matched. The independent grant runs through 31 December 2028 at 23:59:59 UTC+08:00, subject to continued eligibility, revocation and a healthy retention worker. |
| Test2-Holdout | Open with a distinct custodian, one registered plan, zero photos and zero assignments during the audit. |

On follow-up, OrcaTerm resolved the same connection, but Tencent TAT refused commands with
`ResourceUnavailable.AgentNotInstalled`. Current worker and lease freshness, the two timer
states, and the current production schema remain unconfirmed. The scheduled source expiry
was still in the future during staging checks.

Once access is restored, use these checks on the intended production host. Compare lease
timestamps with the host UTC clock and require both `cleanup.ready` and `renewal.ready` to
remain fresh. A general Docker health check alone cannot establish that candidate cleanup
ran successfully.

```sh
dc ps api worker
systemctl list-timers --all auvylen-prune.timer auvylen-records.timer
systemctl show -p Result -p ExecMainStatus auvylen-prune.service auvylen-records.service
dc exec -T worker sh -c 'stat -c "%n %y" /var/lib/auvylen/v12-private-candidate/*.ready'
```

The worker emits `study.automatic_retention` for each scheduled source revision and records
`study.derived_retention_ended` when authorization terminates. Check those audit counts and
the study garbage queue after the scheduled windows. Confirm that expiry removed access to
the due source records, the physical deletion queue drains, the V1.1 seal disappears and
the retained V1.2 plan still verifies. Consent changes, loss of verification and withdrawal
remain effective after source expiry. Preserve the existing authorization terms and leave
source revisions to the reviewed study workflow. Keep the retained slot outside backups.
See [derived retention](derived-retention.md) and [holdout record expiry](phase7a/holdout-expiry.md).
Confirm the first consent's bilingual marker and the sweeper separately before promising
three-year record expiry.

The custodian can verify the **exact existing plan** in a reviewed private container with
the current retention code, correct database and private volume. The file stays with the
custodian. The command returns a boolean and checks the immutable registration, candidate
and review digests, live authorization and retained development constants. It never calls
the evaluator, loads the vision graph or reads holdout media.

```sh
dc exec -T worker python -m aevyra_api.studies.v12_verify_registration < "$PRIVATE_PLAN"
```

The worker's real-evaluation flag is explicitly false in production Compose. The worker
handles retention and does not need evaluation privileges. The API flag gates real custodian
registration, sealing and evaluation approval in `holdout_control.gate`. The same setting gates
the standalone operator evaluator, which has additional checks and requires explicit execution.
The flag difference does not establish that evaluation occurred. Preserve the reviewed API
setting for the active governance workflow and use a separately authorized operator container
for any later evaluation. A matching registration digest alone does not confer evaluation
approval.

## Deploy and roll back a compatible pair

At the audit, PostgreSQL was at `0019_holdout_expiry` while both running images packed
`0018_stripe_credit_purchases`. Current main includes PRs #73 and #74 and packages
`0020_photo_check_request_key`. Recheck all three facts at execution time.

1. Build the approved API image in staging and record its immutable image ID. Prepare an
   independently pinned retention-capable worker image that supports the same migration head.
   Set `WORKER_IMAGE_TAG` explicitly in the rollout inputs. With no override, Compose uses
   `IMAGE_TAG` for both images. Keep the existing Compose project name and private volume.
   Coordinate API and web compatibility with the frontend owner, particularly the request-key
   behavior in PR #74. An AI rollout does not authorize a web rollout.
2. Rehearse with a disposable PostgreSQL schema and synthetic private volume. Verify advance
   from the observed revision and test replacement with both a compatible image and an older
   image. Keep a tested, retention-capable rollback image at the current schema head.
3. For an approved maintenance window, follow the repository's [backup and serialized migration
   procedure](vps-restore.md). Verify encrypted backup and restoration first. Backup inclusion
   is governed by the private-data policy. In particular, do not copy the retained candidate
   into backup storage. Inspect worker lease and pending deletion status before any interruption.
4. Before stopping traffic, run the new image's read-only preflight below. It checks a single
   expected live revision against the migration graph inside the image. Run it for the proposed
   worker too. Serialize the actual migration. Run Alembic's schema check and the strict
   image/database check for both images before opening traffic. Recheck worker leases, volume
   identity, V1 readiness and private plan verification after startup.

```sh
# Reviewed image tags and the observed source revision must already be selected.
dc config --quiet
dc run --rm --no-deps -T api python -m aevyra_api.deployment_check --upgrade-from 0019_holdout_expiry
dc run --rm --no-deps -T worker python -m aevyra_api.deployment_check --upgrade-from 0019_holdout_expiry

# Run only inside the authorized serialized maintenance window.
dc run --rm --no-deps -T api alembic -c services/api/alembic.ini upgrade head
dc run --rm --no-deps -T api alembic -c services/api/alembic.ini check
dc run --rm --no-deps -T api python -m aevyra_api.deployment_check
dc run --rm --no-deps -T worker python -m aevyra_api.deployment_check
dc up -d --no-build --no-deps --wait worker api
```

The strict preflight refuses an unknown, empty, behind or divergent schema revision.
For an older image that lacks the preflight module, inspect its packaged
`alembic heads` and compare it to the database revision before considering it for rollback.
The deployed `0018` images are ineligible for rollback against either `0019` or `0020`.
If the new API must be replaced, keep the compatible worker pinned and healthy. Use a vetted
same-schema API image and recreate only the API. Restore from backup into isolation if no
compatible rollback image exists. Reconcile withdrawals, scheduled expiry, retained authorization
and pending erasures before making a restored dataset accessible. Never delete or restore over
the live private volume as part of an image rollback.

## V1.2 serving preparation

The backend predictor implements one-photo and batch scoring with the same normalized
embedding and clipped head. The private generated-image probe uses it and rechecks authorization
on every encoder call. The consumer registry and registered evaluation implementation remain
unchanged. A later release must provide a separately approved serving artifact and permissions.
The existing grant limits the retained head to private evaluation. Before enabling any serving
route, verify commercial and consent scope, independent results, cold starts, concurrent memory
and failure behavior. Coordinate any UI changes with the frontend owner.

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 uv run python scripts/benchmark-v12-synthetic.py
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 uv run python scripts/benchmark-v12-synthetic.py --rows 300
```

These commands generate all inputs and head parameters. Pass `--encoder-dir` with the reviewed
pinned graph for a CPU ONNX run. Without it the benchmark measures image preprocessing and
the synthetic head. It excludes real encoder resource costs, Gemini, HTTP concurrency and
production process baseline. Run the encoder variant in a 512 MiB, one-CPU container with
generated inputs before using the numbers for a deployment decision.

## Staging results on 31 December 2026

- Built the API runtime image from the branch based on main `7b0130e`. The
  `0019` to `0020` migration and Alembic schema check passed with disposable PostgreSQL.
  The test rejected the packaged `0018` graph before and after the upgrade.
  The staged API returned HTTP 200 from `/ready` and the staged worker produced
  a fresh heartbeat on the isolated PostgreSQL and Redis network.
- The focused suite passed 68 tests. It covered expiry in two waves, V1.2 access after
  source deletion, withdrawal/revocation, the PostgreSQL record expiry guards, and
  exact verification of the existing synthetic plan after expiry. Adding a single
  byte of whitespace to that plan caused refusal.
- Compose rendering verified independently selected API and worker tags, a shared
  private volume, and evaluation enabled in the API only when configured. Repository-wide
  Ruff lint, format and mypy checks passed.

| Synthetic head | Checkpoint | First prediction | Warm median / p95 | Peak RSS |
| --- | ---: | ---: | ---: | ---: |
| 90 rows | 378,322 bytes | 8.8 ms | 7.3 / 14.0 ms | 79.8 MiB |
| 300 rows | 1,241,842 bytes | 8.8 ms | 7.0 / 11.0 ms | 82.5 MiB |

Each run sampled 60 single predictions in the staged Linux API image with a one-CPU
quota, a 512 MiB memory cap and swap disabled. The pinned encoder download returned
HTTP 403, so the table excludes CLIP ONNX load and inference. This remains a release
blocker alongside production revalidation, a verified rollback image, independent
evaluation and release approval. The exact production plan file remains with the
custodian and was unavailable for byte-for-byte verification.
