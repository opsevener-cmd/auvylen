# Import external dataset portraits

The Owner can import reviewed portraits into an open, paused or closed development
study under **Research studies → Import external dataset portraits**. Use this
panel for external sources such as the London and Canada sets. The portrait records
have no contributor or participant consent receipt. The Owner provides a private
research rights review reference and confirms the documented ages, licences,
attribution, consent scope and annotation rights before import.

## Prepare the package

Choose one ZIP with `manifest.csv` or `manifest.json` at its root, or select multiple
JPG/JPEG files and a separate manifest. A separate manifest can also accompany a ZIP
that has no manifest inside it. Match every manifest filename exactly, using ZIP
paths when needed. The limits are 100 portraits per batch, 200 MiB per request, 4 MiB
per JPEG, and 224–4096 pixels per side with a 16 megapixel cap. The existing study
storage capacity and retention apply.

CSV headers or JSON object keys:

```text
filename,dataset,subject_id,age,sex,source_url,licence,attribution,consent_scope_status,sha256,external_labels
```

Provide a source-record age of at least 18. Use the documented sex value or
`unspecified` when the source has no value. Supply the actual licence and attribution,
a source URL without credentials, and the lowercase SHA-256 of the original JPEG.
Use `external_research_allowed` only for documented terms that cover the proposed use.
Enter `external_labels` as a JSON object, with original source names and scale where
available. Use `{}` if none were supplied. In CSV, quote the JSON value as a CSV cell.

The panel reports imported, existing and rejected rows. Download the JSON mapping
and verify the expected subject IDs each have one approved photo UUID. Re-uploading
the same active data returns the same UUIDs as existing. Alternate data with a
conflicting source ID or file hash produces a rejection. The submission audit records
the Owner, timestamp, batch, counts and row-level rejection reasons. Keep the
package, rights evidence and mapping private.

## Scores and export

**Upload AI scores → Download private photo inventory** includes an
`external_rights_sha256` for each imported portrait. Enter those values under
**Reviewed external rights hashes** for the targeted AI scores. Use a stable opaque
rater ID for each rating run. Confirm the documented rights cover the proposed AI
scoring and any processing provider, as well as research use of the resulting scores.

The existing participant assignment queue uses consented participant portraits.
External source labels and AI scores have their own provenance and contribute zero
primary human votes. Choose **Include external research portraits and source labels**
in a closed development study export. The archive records provenance in
`external-portraits.json` and labels in `external-labels.json`. With the AI export
option enabled, `mixed-annotations.csv` identifies human and AI rows and whether the
photo came from a participant or an external dataset. Use the
[private materializer](README.md#export-and-native-training-handoff) to retrieve
the verified JPEGs. External images are placed in `external-images/` and excluded
from the participant training input and commercial export path.

## VPS activation

Deploy from the merged release using the [VPS runbook](ai-score-upload.md#update-the-vps).
Run `alembic upgrade head` and verify `0016_external_study_portraits (head)`.
Enable `STUDY_EXTERNAL_IMPORT_ENABLED=true` in `.env.production` and apply the
existing research Compose stack, including the current Caddy configuration. On a
staging or production server the existing reviewed real-collection settings must
also be enabled to import real subjects. Keep the external upload enabled while
using the external export controls.

For Test1, capture the portrait and primary-rating counts before the import. If all
47 rows pass, the expected result is 137 portraits and 895 primary ratings. The
mapping must contain p091–p100 and c001–c037. A second import of the same package
should report zero added and 47 existing.
