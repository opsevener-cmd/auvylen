# Auvylen VPS operations through OrcaTerm SSH

Use the saved **Auylen-SSH** connection, which logs in as `auylen-ro`. Install
the four observation commands first. Deployment and rollback require a separate
sudoers entry, an owner-approved window and a single-use root ticket. The release
commands replace only the API and require a worker and target API compatible with
the current database schema. For a schema migration or worker replacement, use the
administrator procedure in [V1.2 infrastructure validation](v12-infrastructure-readiness.md).

## Install observation access

Run these commands as root on `VM-0-4-ubuntu`, from a **root-only checkout** of
the reviewed operations change. Compare the installed files with the reviewed
commit. Use a fresh `/etc/auvylen-ops` or inspect the existing directory and files
for safe ownership and absence of symlinks before updating. The regular operator
cannot own or write the dispatcher, its parent directories, the installed probe,
the daemon or any of the deployment inputs.

```sh
test "$(id -u)" = 0
getent passwd auylen-ro
command -v docker python3 systemctl visudo
/usr/bin/docker --host unix:///var/run/docker.sock compose version
namei -l /usr/local/sbin /etc/sudoers.d
install -d -o root -g root -m 0700 /etc/auvylen-ops
install -o root -g root -m 0755 deploy/vps-ops/auvylen-ops /usr/local/sbin/auvylen-ops
install -o root -g root -m 0600 deploy/vps-ops/probe.py /etc/auvylen-ops/probe.py
visudo -cf deploy/vps-ops/auvylen-ops.sudoers
install -o root -g root -m 0440 deploy/vps-ops/auvylen-ops.sudoers /etc/sudoers.d/auvylen-ops
visudo -c
sudo -l -U auylen-ro
id auylen-ro
getfacl -p /var/run/docker.sock
```

Run each line separately over `Auylen-SSH`. Start with retention because the
first Test1 expiry occurs at noon UTC.

```sh
sudo -n /usr/local/sbin/auvylen-ops retention
sudo -n /usr/local/sbin/auvylen-ops health
sudo -n /usr/local/sbin/auvylen-ops models
sudo -n /usr/local/sbin/auvylen-ops revision
sudo -n -l
sudo -n -l /usr/local/sbin/auvylen-ops retention extra
sudo -n -l /usr/bin/docker ps
sudo -n -l /bin/sh
docker ps
```

The last four checks must fail. Also inspect the account's group memberships and
socket ACL to rule out access through an existing grant. Observation commands
emit fixed fields, with no raw records, logs, settings or credential values.
The database probes use read-only transactions. The seal checker uses the
application's existing lock and both worker leases. It checks the registered
candidate seal pin and live retention authorization without running the evaluator
or opening holdout media. The model probe hashes the V1 files without loading
CLIP. The two Alembic reports show the live and packaged revisions for each
image even when they differ.

## January 1 verification

Record the UTC timestamp and the output of `retention` immediately after install.
Compare Test1 participant expiry times with the 31 December audit. The scheduled
first participant source expiry is **2027-01-01 12:11:03 UTC**. The last participant
source expiry is **2027-01-02 12:40:09 UTC**. The external sources are on a separate
January 17 schedule.

Repeat after the first sweep and after the final participant sweep. Confirm that
due rows transition to deleted, `study.automatic_retention` advances and
`test1_pending_erasure` drains. Review the two timer states and last service
results. Verify that the V1.1 seal is gone after its 12:00 UTC expiry and that
`v12_authorization_verified` stays true, with private-evaluation-only scope and
the original end date. Pending erasures are database outbox counts, so investigate
a persistent backlog or failed timer with the administrator. Distinguish an
invalid authorization, stale worker lease or missing registration from a timed-out
SSH request. Do not backdate or reauthorize anything to make a check pass.
Only the custodian can check the exact plan bytes with the separate verifier.

## Stage an approved API-only release

1. Land PR #76 through GitHub review and stage approved API and worker images
   against the live schema as described in the existing rollout runbook. Prepare
   a same-schema rollback API with the preflight module, independently pin the
   retention-capable worker, and rehearse both image switches with generated
   data. If the live schema and worker history still differ, the administrator
   must complete the serialized migration and worker rollout first. Keep the
   retention worker and private volume available. Do not use an older worker
   or roll the schema backward with this interface.
2. In the approved window, perform the existing backup and compatibility checks.
   From the reviewed root-only checkout, install the following. Substitute the
   path of the administrator-verified **active** production environment file
   if it differs from the documented `/opt/auvylen-b/.env.production`. Avoid redirecting
   Compose's expanded configuration to a working directory or to OrcaTerm.

   ```sh
   install -o root -g root -m 0600 /opt/auvylen-b/.env.production /etc/auvylen-ops/production.env
   install -o root -g root -m 0600 /dev/null /etc/auvylen-ops/release.lock
   install -o root -g root -m 0600 docker-compose.prod.yml /etc/auvylen-ops/deploy.compose.yml
   install -o root -g root -m 0600 docker-compose.prod.yml /etc/auvylen-ops/rollback.compose.yml
   ```

3. In each root-only Compose copy, make the **API** `image:` the literal reviewed
   local tag for that direction, for example `auvylen-api:<release-specific-tag>`.
   Keep the active API config and variables, and materialize any site-specific
   overrides in these files after review. Use a production Compose file with
   no `include`, `extends` or externally writable configuration. Review relative
   paths after relocating the file. The API must use the existing named private
   volume, with no host bind mounts. The dispatcher compares the target image defaults plus resolved API
   environment with the running container and requires the existing private
   volume. Check any Docker-client proxy defaults before staging the release.
   Effective proxy variables already used by the running API must be represented
   in the reviewed Compose configuration so the equality check can verify them. It cannot activate new environment flags. The administrator must
   review image code and defaults for any behavior changes, including scoring and
   evaluation. Keep the production CLI configuration and plugins root-controlled.
   Coordinate all admin-side Compose and image changes with this release window.
4. As root, verify the live `revision` and `retention` reports and obtain the
   running API and worker image IDs and the reviewed local target image ID. Set
   `AU_TO_REF` to the reviewed local target tag before running these checks.

   ```sh
   /usr/local/sbin/auvylen-ops revision
   /usr/local/sbin/auvylen-ops retention
   docker inspect --type container --format '{{.Image}}' auvylen-b-api-1 auvylen-b-worker-1
   docker image inspect --format '{{.Id}}' "$AU_TO_REF"
   ```

   For one direction at a time, create the corresponding root-only ticket from
   values you have verified. The example uses environment variables set by the
   administrator in the root shell. Set `AU_OP` to `deploy` or `rollback`,
   `AU_FROM_API`, `AU_WORKER` and `AU_TO_ID` to full immutable `sha256:…`
   values, `AU_TO_REF` to the exact approved target tag, and `AU_REVISION` to
   the verified compatible revision. There is no automatic ticket creation from
   the current VPS state. A rollback ticket must pin the API image present after
   the deployment attempt.

   ```sh
   test "$AU_OP" = deploy || test "$AU_OP" = rollback
   : "${AU_FROM_API:?}" "${AU_WORKER:?}" "${AU_TO_REF:?}" "${AU_TO_ID:?}" "${AU_REVISION:?}"
   umask 077
   flock /etc/auvylen-ops/release.lock /usr/bin/python3 -I - \
       "$AU_OP" "$AU_FROM_API" "$AU_WORKER" "$AU_TO_REF" "$AU_TO_ID" "$AU_REVISION" <<'PY'
   import json
   import sys
   from datetime import UTC, datetime, timedelta
   from pathlib import Path

   operation, before, worker, ref, image, revision = sys.argv[1:]
   if operation not in ("deploy", "rollback"):
       raise SystemExit("Invalid release direction")
   folder = Path("/etc/auvylen-ops")
   if any((folder / f"{item}.json").exists() for item in ("deploy", "rollback")):
       raise SystemExit("Remove the superseded release ticket as root under the lock first")
   with (folder / f"{operation}.json").open("x") as ticket:
       json.dump({
           "expires_at": (datetime.now(UTC) + timedelta(minutes=20)).isoformat(),
           "from_api": before, "worker": worker, "to_ref": ref, "to_id": image,
           "revision": revision,
       }, ticket)
   PY
   ```

5. Root can run the dispatcher directly. If delegating the approved operation to
   `auylen-ro`, install the two exact release rules only for the approved window.

   ```sh
   visudo -cf deploy/vps-ops/auvylen-release.sudoers
   install -o root -g root -m 0440 deploy/vps-ops/auvylen-release.sudoers /etc/sudoers.d/auvylen-release
   visudo -c
   ```

   Over `Auylen-SSH`, use `sudo -n /usr/local/sbin/auvylen-ops deploy` or
   `sudo -n /usr/local/sbin/auvylen-ops rollback` for the direction the owner
   approved. The dispatcher serializes both directions, consumes the ticket
   before the candidate preflight, checks the API after replacement and confirms
   that the same worker stayed running and retention remains valid. On a
   timeout, inspect the current state before issuing any new ticket. There is no
   automatic retry or rollback. Confirm `/health`, `/ready`, and all four
   observation outputs. Root should remove the window's release sudoers file
   and any remaining tickets under the release lock, then rerun `visudo -c`.
   Sudo records invocation and the dispatcher records the operation and applied
   image in the system log. The reviewed migration and backup runbook remains
   necessary for schema changes.

## January 1 staging rehearsal

The isolated Compose rehearsal used PostgreSQL 18, Redis 8, the API and retention
worker from the PR #76 staging build, and two distinct staging API image IDs.
Only the API images substituted hash pins for generated V1 fixture files. The
observation and release rules were installed with real sudo in a disposable
administrator container. The unprivileged account could run the four observation
commands. Sudo denied extra arguments, a shell, direct Docker calls, environment
preservation, and release commands before delegation. The account could neither
write the launcher and its directories nor access the Docker socket.

The release command refused missing, expired, reused and schema-incompatible
tickets, as well as an environment mismatch. With a valid single-use ticket the
target API reached healthy status. The running worker container and
`0020_photo_check_request_key` database revision stayed the same. The actual
worker then expired 60 generated Test1 sources. It wrote the scheduled-retention
audit event, removed all 60 files and drained the erasure queue. The registered
synthetic V1.2 candidate retained its independent authorization. A newly approved
rollback restored the prior API image, with the same healthy worker, volume and
schema, and the observer still verified V1.2. The isolated stack had no frontend,
proxy or systemd. The two production systemd timer results were checked separately
over SSH.
