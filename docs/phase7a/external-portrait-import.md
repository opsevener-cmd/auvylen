# Import external dataset portraits

The Owner can import reviewed portraits into an open, paused or closed development
study under **Research studies → Import external dataset portraits**. Use this
panel for external sources such as the London and Canada sets. The portrait records
have no contributor or participant consent receipt. The Owner provides a private
research rights review reference and confirms the documented ages, licences,
attribution, consent scope and annotation rights before import.

## Prepare the package

Choose one ZIP with one root CSV or JSON file whose name contains `manifest`,
or select multiple JPG/JPEG files and a separate manifest. A separate manifest
can accompany a ZIP. If a manifest is also embedded, its bytes must match.
Root README text and non-manifest JSON metadata do not count as portraits. Match every manifest filename exactly, using ZIP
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

The v2 and flat v3 CSV layouts also accept `license` as an alias for `licence`.
If both are populated they must agree. The importer checks optional `bytes` and
the required SHA-256 against the original file. It accepts `external_labels_json`
as an alias for `external_labels`. It retains photo_key, Ember scores and external
crowd values under `manifest_columns` in source labels, never as primary ratings.
The exact declaration `research_approved_asserted_by_owner; commercial_training_scope_not_verified`
is retained there and maps to research-only permission under the existing Owner
review. It grants no commercial rights.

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

After upgrading, verify the **running** Caddy policy using a read-only request
(replace HOST and STUDY_UUID). No cookie or portrait is needed.

```sh
curl -sS -D - -o /dev/null "https://HOST/api/v1/research/studies/STUDY_UUID/external-imports" | grep -i x-auvylen-upload-policy
```

Expect `external-200MiB` even though GET is not an import method. A stale proxy
may still apply the 1 MB default. If missing, recreate the proxy with the same
production Compose options and `up -d --no-deps --force-recreate proxy`.
Check API and proxy logs around the attempt before retrying an interrupted upload.
Do not share session cookies, private manifests or images.

### Upload transport checks

The GET header only proves the matcher. To prove the running proxy passes a large
**POST** to FastAPI, send a 6.1 MB throwaway body without cookies (nothing can be stored;
the API refuses it by Origin/CSRF after reading it):

```sh
head -c 6100000 /dev/zero > /tmp/transport-check.bin
curl -sS -o /dev/null -D - -F 'review={}' -F 'archive=@/tmp/transport-check.bin;filename=check.zip;type=application/zip' "https://HOST/api/v1/research/studies/00000000-0000-4000-8000-000000000001/external-imports" | grep -i -E '^HTTP|x-request-id|x-auvylen-upload-policy'
```

Expect `HTTP/2 403`, an `x-request-id` and `external-200MiB`. A 413 **without**
`x-request-id` means Caddy refused the size (stale proxy); a 502/504 without it means the
proxy could not reach the API.

The web client now runs `POST .../external-imports/preflight` (same Owner, fresh
sign-in, Origin/CSRF and study-state checks, no upload) before sending the batch, so a
stale Owner sign-in shows the sign-in prompt instead of an interrupted upload. If the
upload itself is refused, the API reads (up to 32 MiB / 60 s) and discards the body
before answering, so the status reaches the browser. Error messages show the HTTP
status and the API request ID, or say that the proxy answered.

A stale Owner sign-in is confirmed inside the import panel ("Confirm it's you"), which
scrolls into view and then repeats the same import. Every attempt ends in the panel with
the receipt, an error with its HTTP status (or "no HTTP status"), or that prompt.

Each import attempt logs fixed-vocabulary events in the API container (no payload,
cookie or file names): `study_external_import_preflight` (`status_code`, `detail`, e.g.
403 `study_fresh_signin`), `study_external_import_admitted`,
`study_external_import_received` (`received_bytes`), `study_external_import_completed`
(counts in `detail`), `study_external_import_refused` (`status_code`, `stage`
admission/transfer/import, `detail`, `drained`) and
`study_external_import_client_disconnected`. No `admitted` line for an attempt means
the POST was refused before the upload or never reached the API.

```sh
docker logs --since 2h "$(docker ps -q -f name=api | head -n1)" 2>&1 | grep -E 'study_external_import|"status_code": (4|5)'
```

For Test1, capture the portrait and primary-rating counts before the import. If all
47 rows pass, the expected result is 137 portraits and 895 primary ratings. The
mapping must contain p091–p100 and c001–c037. A second import of the same package
should report zero added and 47 existing.
