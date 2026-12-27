# Three-year record expiry for new independent holdouts

PostgreSQL migration 0019 enables this policy only for real independent studies whose
**first** immutable consent ends in both languages with the exact final line
`HOLDOUT-3Y-V1` (no punctuation or trailing newline). Keep it and the retention terms
in every subsequent version. This is an operator opt-in marker, not review evidence.
Verify both texts before publishing. SQLite retains the original unconditional guards.

The study ends at final collection close. Reopening requires another close. Sealing,
automatic photo expiry and later withdrawal do not reset the three calendar years (UTC).
Close abandoned collections too. A pending deletion, unremoved portrait or unexpected
export blocks the transaction and requires investigation. The next successful sweep
removes the study, study audit, consent versions, receipts, memberships, assignments
and erased photo rows together. Direct edits to evidence remain prohibited.
Account-level partition and duplicate-prevention records and independent administrator
security logs remain under separate policies. Review and disclose their scope and
duration separately before enrollment. Never reuse expired holdouts.

## Operator rollout

1. Check the backup and restore process and obtain migration approval. Upgrade via
   the normal serialized production Alembic gate. Do not recreate app containers
   or revert the research worker to a stale image. Use the matching reviewed
   scripts in /opt/auvylen-b. No timer starts automatically on merge or migration.
2. Run `python3 -I scripts/prune_backups.py` and `bash scripts/expire-holdouts.sh`
   without arguments for counts only. Investigate unexpected counts before installation.
   The archive sweep can delete the last local backup if creation has been failing.
3. Install the four deploy/systemd/auvylen-{prune,records}.{service,timer} files as
   root-owned 0644 units under /etc/systemd/system. Run `systemctl daemon-reload`
   then `systemctl enable --now auvylen-prune.timer auvylen-records.timer`.
   Inspect both services' exit status and journal after the first run and alert on
   failures, missed sweeps and stale backups. Stop both timers before rollback.
4. The 15-minute sweeps are independent of backup creation. The local archive sweep
   uses UTC names from backup-prod.sh, starts one hour before day 16, and shares
   /run/auvylen-backup.lock with the scheduled backup. The existing successful-backup
   prune may expire files earlier. Restore into isolation and reapply deletions
   before granting access. Outages can delay expiry. Check clock sync, failed staging
   directories, provider snapshots, additional copies and off-site retention separately.
   A local timer cannot enforce retention on external systems.

## Bilingual replacement wording for review

Encrypted local backups may retain deleted data for up to 16 days after backup creation.
We retain the study consent versions, acceptance times, pseudonymous participant codes,
membership and verification references and study audit entries for three years after the
final close of collection. Automated cleanup then removes the study records. Separate
account-level participation safeguards and administrative security logs are outside this
study deletion schedule.

本地加密备份中的已删除数据可能保留至备份创建后最多 16 天。自最终结束收集之日起，
我们保留研究同意书版本、接受时间、化名参与编号、成员及核验记录编号和研究审计记录
三年，期满后自动清理该研究的记录。账户层面的参与限制记录及管理安全日志另行管理，
不在这项研究清理范围内。

Only use the wording after operational verification and the relevant review.
