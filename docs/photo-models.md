# Photo check models: Gemini and Auvylen V1

`/photo-check` shows one entrance per model. Each has its own page, terms, switch and result.

| | Gemini photo check | Auvylen V1 |
| --- | --- | --- |
| Page | `/photo-check/gemini` | `/photo-check/auvylen-v1` |
| Does | Ranks photos, photo tips, what suits you, AI impression, roast | One score from 1 to 7 per photo |
| Photos sent to Google | Yes, with consent | Yes, with consent, for screening only |
| Consent version | `gemini-paid-v2` | `auvylen-v1-screened-v1` |
| Switch | `FREE_HOOK_ENABLED` | file `photo-check-beta/standalone-enabled` |
| Quota, Credits, Gemini budget | Unchanged | No quota or Credits. 5 checks per account per UTC day, within the shared Gemini budget |
| Stored | Result for 30 days, never photos | Never photos or scores; only a cost record |
| **State in this release** | As configured | **Off** until the owner switches it on |

The older option that adds the V1 score to a finished Gemini check still exists. It has a third,
separate switch (`photo-check-beta/enabled`) and is described in [photo-check.md](photo-check.md#optional-auvylen-ai-score-beta).
V1 also needs Gemini to be on and within its daily budget: no screening, no score.

## How a V1 check works

1. The user answers "Are you 18 or older?". "No" ends there. This is asked on every visit.
2. They accept the V1 terms, which say that Google receives the photos.
3. They choose photos and confirm "This is me and I'm 18+" for every upload.
4. Gemini screens the photos with the same prompt, refusals and 6/10 quality gate as the photo check.
5. Auvylen's own model scores only the photos that Gemini did not refuse.

Gemini refuses a photo if it is explicit, has no person or several people, is not a photograph, or shows someone who
might be under 18. The last case only says "We can't analyse this photo." If Gemini fails, or does not answer for
every photo, no score is given at all. Its own scores and comments are discarded.

**Limits.** Step 1 is the user's own statement, not proof of age. Gemini's impression of age can be wrong in both
directions, and its miss rate has not been measured. This is a filter, not age verification. If a law or a partner requires
verified age, use a specialist provider. Do not collect photos of minors to test this.

## Adding V2

Add one `NativeModel` to `NATIVE_MODELS` in `photo_check/native.py`: slug, version, score range,
private directory, required files, release review and loader. Add its name to `photoModelCopy`, a page, and its
path to `api-proxy-policy.ts`. It then gets the same consent, screening, limits, logs and monitoring. V2
also has to pass its own release gate; nothing here approves it.

## API

| Request | Purpose |
| --- | --- |
| `GET /api/v1/photo-check/models` | Every entrance with its availability |
| `POST /api/v1/photo-check/models/auvylen-v1/consent` | Accept the V1 terms |
| `POST /api/v1/photo-check/models/auvylen-v1/analyses` | Score 1 to 5 photos |

`/status`, `/consent` and `/analyses` for Gemini are unchanged. There is no migration.

## Monitoring

```bash
dc exec -T api python -m aevyra_api.photo_check.monitor --days 7 </dev/null
```

It prints counts and states only: checks by result, photos that passed or missed the quality gate, today's
Gemini spend, and each model's availability. It never prints accounts, photos, scores, references or keys.

Log events, without any identifier: `photo_beta_scored`, `photo_beta_skipped` (`switched_off` or
`no_eligible_photo`), `photo_beta_unavailable`, `native_check_completed` and `native_check_failed`.
