# Auvylen V1: production check, rollout and rollback

V1 has two separate switches in `$PRIVATE_MODEL_ROOT/photo-check-beta`. Both need the rights check below.

| File | Opens |
| --- | --- |
| `enabled` | The V1 score added to a Gemini check |
| `standalone-enabled` | The Auvylen V1 page, screened by Gemini ([how it works](photo-models.md)) |

## Stop: confirm the rights first

`policy_passed` means that the private release form is complete. **The code cannot check that its
answers are true.** Before switching V1 on, compare the form with the sources:

- **London photos.** The publisher licenses the set under CC BY 4.0, but the people pictured consented to
  use in lab and web studies and to illustrate research. That does not clearly cover scoring
  consumers. AGENTS.md forbids user-facing use without suitable subject consent.
- **Canada photos and ratings.** Confirm the licence, the consent and the ages from the source document.
- Ratings, synthetic images and the CLIP encoder each need their own confirmed permission.

If any answer is unclear, keep the switch off and ask the publisher or a lawyer. Never put the review
document or its references in Git or chat.

## Find out why no score appears (read-only)

Run one line at a time on the VPS, as root in `/opt/auvylen-b`, with the usual `dc` helper.

```bash
dc exec -T api sh -c 'ls "$PRIVATE_MODEL_ROOT/photo-check-beta"' </dev/null
dc logs --no-log-prefix --since 72h api | grep -oE 'photo_beta_(scored|unavailable|skipped)' | sort | uniq -c
dc exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "SELECT p->>\$\$quality_passed\$\$, count(*) FROM photo_check_analyses, json_array_elements(result->\$\$photos\$\$) p WHERE created_at > now() - interval \$\$7 days\$\$ GROUP BY 1"' </dev/null
docker inspect -f 'oom={{.State.OOMKilled}} restarts={{.RestartCount}} image={{.Config.Image}}' $(dc ps -q api)
docker stats --no-stream --format '{{.Name}} {{.MemUsage}}'
```

| Result | Meaning |
| --- | --- |
| No file named `enabled` | V1 is off. This is the expected state until activation |
| `enabled` exists, no `photo_beta_scored` | Look at the next two rows |
| Only `false` rows from the database | No photo reached 6/10 quality, so no score is shown |
| `photo_beta_unavailable` | The model failed. The log line has the error class |
| `oom=true`, or the API near 512 MB | Not enough memory for the model in the API container |

A user also sees no score when Gemini itself fails, or when the photo is refused.

## Switch on, after the owner approves

1. Back up: `scripts/backup-prod.sh`, as in [vps-restore.md](vps-restore.md).
2. Run `photo_beta check` ([commands](photo-check.md#operator-checks-and-live-switch)). It changes nothing.
   Every file must be `verified`, the review `policy_passed` and the self-test `passed`.
3. Run `photo_beta enable`. No restart or rebuild is needed.
4. Check one good, well-lit photo of yourself at `/photo-check/gemini`. Expect "Auvylen AI score (beta)".
5. Confirm one `photo_beta_scored` line, then check memory again with `docker stats`.
6. Look again after an hour and after a day. Typical scores should fall around 1.7 to 4.8.

To open the Auvylen V1 page as well, after steps 1 and 2:

```bash
dc exec -T api sh -c 'touch "$PRIVATE_MODEL_ROOT/photo-check-beta/standalone-enabled"' </dev/null
```

Then run the monitor (`standalone` must say `ready`) and check one photo of yourself at `/photo-check/auvylen-v1`.

Roll back if scores are often 5 to 7, `photo_beta_unavailable` appears, or the API restarts or stays above
about 450 MB.

## Roll back

```bash
dc exec -T api sh -c 'cd "$PRIVATE_MODEL_ROOT/photo-check-beta" && rm -f enabled standalone-enabled' </dev/null
```

This turns both off. It takes effect on the next check. The Gemini result is unaffected. Run `dc restart api` to free the model's
memory. If the release itself is faulty, set the previous `IMAGE_TAG` and run `dc up -d --wait`; the photo model
release has no migration, so the database does not change.
