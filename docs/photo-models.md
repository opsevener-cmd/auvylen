# Photo check models: Gemini and Auvylen V1

`/photo-check` shows one entrance per model. Each has its own page, terms, switch and result.

| | Gemini photo check | Auvylen V1 (standalone) |
| --- | --- | --- |
| Page | `/photo-check/gemini` | `/photo-check/auvylen-v1` |
| Does | Ranks photos, photo tips, what suits you, AI impression, roast | One score from 1 to 7 per photo |
| Photos sent to Google | Yes, with consent | Never |
| Consent version | `gemini-paid-v2` | `auvylen-native-v1` |
| Switch | `FREE_HOOK_ENABLED` | file `photo-check-beta/standalone-enabled` |
| Quota, Credits, Gemini budget | Unchanged | Not used. Free, with a rate limit |
| Stored | Result for 30 days, never photos | Nothing |
| **State in this release** | As configured | **Closed: safeguards missing** |

The older option that adds the V1 score to a finished Gemini check still exists. It has a third,
separate switch (`photo-check-beta/enabled`) and is described in [photo-check.md](photo-check.md#optional-auvylen-ai-score-beta).
None of the three switches affects another.

## Why standalone V1 is closed

In the Gemini check, Gemini decides whether a photo may be judged at all. V1 only produces a
number, for any picture. Without Gemini, each of these jobs needs a local replacement:

| Safeguard | Replaces Gemini's refusal of | State |
| --- | --- | --- |
| `explicit` | Nudity or sexual content | Missing |
| `minor` | A person who might be under 18. It may only refuse; adulthood always comes from the user's statement | Missing |
| `person` | No person, several people, or not a photograph | Missing |
| `quality` | Photos below the 6/10 quality gate | `BasicQuality` checks size, exposure and blur. Its limits are provisional and not validated, so it is not in use |

Already in place: bounded image decoding, "This is me and I'm 18+" on every upload, separate consent, the
private release review, neutral refusal messages, no stored photos or scores, and anonymous logs.

`safeguards.REVIEWED` is empty, so V1 reports `safeguards_pending` and refuses requests before it reads
a photo. **No setting or file can override this.** Adding a safeguard needs a reviewed code change. A
safeguard that fails to run withholds every score in the request.

### Before adding a safeguard

1. The code and weights allow commercial use, and the training data passes the rules in AGENTS.md.
2. It runs on the VPS CPU inside the API's 512 MB limit, together with the V1 encoder.
3. It is measured on lawful, consented test material, and compared with the Gemini check on the same
   photos. Record missed refusals and wrong refusals. Missed refusals decide the matter.
4. The `minor` safeguard needs a specialist or licensed provider for its evaluation. Do not collect
   photos of minors to test it.
5. The owner approves the measured result in writing.

## Adding V2

Add one `NativeModel` to `NATIVE_MODELS` in `photo_check/native.py`: slug, version, score range,
private directory, required files, release review and loader. Add its name to `photoModelCopy`, a page, and its
path to `api-proxy-policy.ts`. It then gets the same consent, safeguards, limits, logs and monitoring. V2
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
