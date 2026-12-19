# External human rating import

The Owner can use **Import external human ratings** beside **Upload AI scores**
in an open, paused or closed development study. Both annotation portals use
the existing `STUDY_AI_IMPORT_ENABLED=true` operational switch and require a
recent Owner sign-in. Holdouts, unapproved, removed and expired portraits are
ineligible. Find eligible IDs using **Download private photo inventory**.

Upload a JSON array containing 1–500 rows:

```json
[
  {
    "photo_id": "00000000-0000-4000-8000-000000000001",
    "rater_code": "H1",
    "score": 6,
    "scale": "1-7"
  }
]
```

Use stable, opaque codes (case-sensitive, 1–80 ASCII characters; no personal
identifiers). The scale is an inclusive canonical integer range (e.g. `1-7`,
`0-10`, endpoints 0–999); numeric scores including fractional scores are
accepted within that range. Nothing is rescaled. Review the recorded rights
for each image and the external ratings before import, retain the private
review record and enter its opaque reference. Confirm that the ratings were
provided independently by adult humans, not generated or simulated by AI.
The software records the attestation but cannot independently verify it.

Each eligible photo/rater pair has exactly one stored row. A new request with
the same pair updates its score, scale and review reference; duplicate pairs
within a file reject subsequent rows. Malformed or unavailable rows are
rejected individually, with one-based row positions and reasons. A successful
request commits its valid rows together. Exact request-key retries return the
original receipt without writing changes. New imports and corrections revoke
existing exports; withdrawing/deleting a photo erases its external ratings.

The Owner sees primary, external human and AI counts separately, including
per portrait. External human labels do not change study assignments, quality
checks, eligibility thresholds, the primary counter or native training labels.

The private development export includes `external-human-ratings.csv` by
default for eligible exported portraits, with photo ID, image path, source
(`external_human`), rater code, raw score, scale, opaque review reference and
last update time. Uncheck the external human ratings option to omit this
research file. Include external research portraits to export ratings linked
to those portraits. Existing primary and AI files remain unchanged; external
human ratings never qualify a portrait for a primary training export.
Commercial materialization requires an export without external research
portraits or external human ratings.

Migration `0017_external_human_ratings` is additive and includes an erasure
trigger. Apply using the existing reviewed VPS migration procedure. Keep the
migration applied if rolling back application code, and do not import real
ratings until the rights and independence review is complete.
