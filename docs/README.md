# Auvylen documentation

Start with the [README](../README.md) for what exists today, and [AGENTS.md](../AGENTS.md) for the rules every change
must follow. **Current guides** describe how things work now. Old reports are in [history/](history/). If the two
disagree, trust the current guide.

## Current guides

**Live server**
- [Update, back up, restore and roll back the VPS](vps-restore.md) · [Memory limits](memory-budget.md)
- [Auvylen V1: check, switch on, roll back](v1-rollout.md)
- [Security boundary](production-security.md) · [Set up a new server](deployment.md) ·
  [Alternative cloud backups](cloud-backups.md)

**Photo check**
- [The two entrances, how V1 works, adding V2, monitoring](photo-models.md)
- [Gemini photo check: feedback, free checks, Credits, settings, V1 score](photo-check.md)

**Accounts and money**
- [Accounts](accounts.md) · [Account deletion](account-erasure.md) · [Owner administration](owner-account.md)
- [Credits](credits.md) · [Redemption codes](redemption-codes.md) · [Stripe, test mode only](stripe-checkout.md)
- [Payments](payments.md) and [order lifecycle](order-lifecycle.md) of the development-only mock orders

**Studies (Phase 7A)**
- [Overview](phase7a/README.md) · [Before real collection](phase7a/rollout.md) ·
  [Server checklist](phase7a/vps-ops-checklist.md) · [Consent sample](phase7a/consent.md)
- V2 holdout: [runbook](phase7a/holdout-campaign.md) · [consent sample](phase7a/holdout-consent.md) ·
  [sealed evaluation](phase7a/sealed-holdout-evaluation.md) · [rehearsal report](phase7a/holdout-rehearsal-report.md)
- Imports: [portraits](phase7a/external-portrait-import.md) · [human ratings](phase7a/external-human-rating-import.md) ·
  [AI scores](phase7a/ai-score-upload.md) · [reusing an older study](phase7a/legacy-study-reuse.md)
- [Photo-random experiment](phase7a/photo-random-experiment.md) ·
  [Retention: expiry, withdrawal, derived artifacts](derived-retention.md)

**Models and research**
- [1–10 scoring model](aesthetic-scoring.md) and its
  [release gate and data rights rules](aesthetic-scoring.md#release-gate-minimum-engineering-checks-not-scientific-approval)
- [Native 1–7 research](native-aesthetic/README.md) and its [release roadmap](native-aesthetic/scoring-milestone/README.md) ·
  [Independent evaluation plan](native-aesthetic/independent-cohort/README.md) ·
  [London pilot](native-aesthetic/london-pilot/README.md)
- [Personal preference models](custom-preference-models.md) · [Research wizard](research-wizard-ux.md) and its
  [release checklist](release/research-wizard-release.md)
- [Image feature extractors and licences](pretrained-representation.md) ([licence files](licenses/)) ·
  [ComboLoss assessment](comboloss-assessment.md), not in use
- [Face evaluation workflow](evaluation/adult-face-workflow.md)

**Development**
- [Run and test the code](development.md) · [Architecture](architecture.md) · [Names that must not change](brand-rename.md)
- [Codespaces preview](codespaces-private-preview.md) · [Codespaces login](codespaces-login-origin.md) ·
  [Original cloud handoff](cloud-development.md)

## Historical records

Kept as evidence. Only their location and links have changed.

| Date | Record |
| --- | --- |
| 2026-10-06 → 10-17 | [Verification history](history/verification.md) (Phase 0–3 test evidence) |
| 2026-10-12 | [Phase 3 report](history/phase3-report.md) |
| 2026-10-11/12 | [Phase 4A plan](history/phase4a.md) · [Phase 4A completion report](history/phase4a-report.md) |
| 2026-10-12 | [Recovery and cloud transition](history/recovery-cloud-transition.md) |
| 2026-10-12 | [Phase 4B master instruction](history/phase4b-master-instruction.md) (authorizing brief, referenced by AGENTS.md) |
| 2026-10-12 | [Phase 4B core training report](history/phase4b-training-report.md) |
| 2026-10-14 | [Phase 4B pretrained representation report](history/phase4b-representation-report.md) |
| 2026-10-14 | [Codespaces preview verification](history/codespaces-preview-report.md) |
| 2026-10-17 | [Phase 4B progress](history/phase4b-progress.md) · [Owner verification](history/owner-verification.md) |
| 2026-10-19 | [Phase 5 report](history/phase5-report.md) ([measurements and screenshots](history/phase5/)) |
| 2026-10-26/27 | [Phase 6 report](history/phase6-report.md) · [Phase 6 independent review](history/phase6-codex-review.md) ([benchmarks](history/phase6/)) |
| 2026-10-27 | Visual refresh: [overview](history/visual-refresh/README.md) · [premium refinement](history/visual-refresh/premium-refinement.md) · [final review](history/visual-refresh/premium-review/README.md) |
| 2026-11-01 | [Native model improvement audit](native-aesthetic/improvement-audit-2026-11-01.md) · [PR #13 independent review](native-aesthetic/pr13-independent-review.md) |
| 2026-11-07 | [Phase 7A original verification](phase7a/verification.md) · [Phase 7A peer review (PR #16)](phase7a/peer-review.md) · [Scoring milestone and Phase 7A integration review](history/scoring-milestone-peer-review.md) |
| 2026-11-24 | [Free photo-quality hook design](history/free-hook-design.md), replaced by the photo check guides |
| 2026-11-11 | [Repository audit and clean-up](history/2026-11-11-repository-audit.md) |

Earlier evaluation outputs on generated data live in [evaluation/](evaluation/). They are
synthetic benchmarks, never human-rating evidence.

## Conventions

- Screenshots are committed only through narrowly scoped `.gitignore` exceptions and must
  show generated fixtures, never real participants or real predictions.
- Never commit private photographs, ratings, model weights, exports or credentials. The
  repository is public.
- A new guide goes under the matching section above. A dated report goes in `history/`.
