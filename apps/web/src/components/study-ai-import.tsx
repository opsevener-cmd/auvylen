"use client";

import {useState, type FormEvent} from "react";
import type {StudyAIImport, StudyAIImportResult} from "@auvylen/contracts";
import {accountRequest} from "@/lib/account-api";
import {
  studiesPath,
  studyAIFileSchema,
  studyAIImportSchema,
  studyAIReference,
  studyConsentDigest,
  studyErrors,
} from "@/lib/studies-api";
import {useI18n} from "./i18n/provider";

const example = [
  {photo_id: "00000000-0000-4000-8000-000000000001", rater_id: "agent-1",
    model_version: "model-version", protocol_version: "rubric-v1", score: 4},
];

export function StudyAIUpload({studyId, run, download, imported}: {
  studyId: string;
  run: (action: () => Promise<unknown>) => Promise<void>;
  download: (path: string, name: string) => Promise<void>;
  imported: () => void;
}) {
  const {t} = useI18n();
  const [file, setFile] = useState<File | null>(null);
  const [hashes, setHashes] = useState("");
  const [externalHashes, setExternalHashes] = useState("");
  const [reference, setReference] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [result, setResult] = useState<StudyAIImportResult | null>(null);
  const [error, setError] = useState("");
  const endpoint = `${studiesPath}/${studyId}/ai-annotations`;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file || !confirmed) return;
    setError("");
    setResult(null);
    const splitHashes = (value: string) => [...new Set(value.trim().split(/\s+/).filter(Boolean))];
    const consentHashes = splitHashes(hashes);
    const rightsHashes = splitHashes(externalHashes);
    if (![...consentHashes, ...rightsHashes].every(hash => studyConsentDigest.test(hash))
        || (!consentHashes.length && !rightsHashes.length)
        || consentHashes.length > 250 || rightsHashes.length > 250
        || !studyAIReference.test(reference.trim())) {
      setError("Enter reviewed consent hashes and an opaque review reference.");
      return;
    }
    if (file.size > 192 * 1024) {
      setError(studyErrors.study_ai_payload_size);
      return;
    }

    let parsed: unknown;
    try {
      parsed = JSON.parse(await file.text());
    } catch {
      setError(studyErrors.study_ai_invalid_payload);
      return;
    }
    const annotations = studyAIFileSchema.safeParse(parsed);
    if (!annotations.success) {
      setError(studyErrors.study_ai_invalid_payload);
      return;
    }
    const body: StudyAIImport = {
      idempotency_key: crypto.randomUUID(),
      annotations: annotations.data,
      reviewed_consent_sha256: consentHashes,
      reviewed_external_rights_sha256: rightsHashes,
      review_reference: reference.trim(),
      rights_confirmed: true,
    };
    await run(async () => {
      const saved = await accountRequest(endpoint, studyAIImportSchema, body);
      setResult(saved);
      if (saved.added > 0) imported();
    });
  }

  return <section className="study-panel" aria-labelledby="study-ai-heading">
    <h3 id="study-ai-heading">{t("Upload AI scores")}</h3>
    <p className="mt-3 text-sm">{t("Match each score to an approved photo ID. Use a stable ID for each AI rater and include the exact model and scoring protocol versions.")}</p>
    <button type="button" className="button-secondary mt-4" onClick={() => void run(
      () => download(`${endpoint}/photos`, "auvylen-ai-photo-inventory.json"),
    )}>{t("Download private photo inventory")}</button>
    <details className="mt-4">
      <summary>{t("AI score JSON example")}</summary>
      <pre className="mt-2 overflow-x-auto text-xs">{JSON.stringify(example, null, 2)}</pre>
    </details>
    <form className="study-form mt-4" onSubmit={submit}>
      <label>{t("AI score file (JSON, 1–250 scores)")}
        <input type="file" accept=".json,application/json" required
          onChange={e => {setFile(e.target.files?.[0] ?? null); setResult(null); setError("");}} />
      </label>
      <label>{t("Reviewed consent hashes, one per line")}
        <textarea value={hashes} onChange={e => setHashes(e.target.value)} maxLength={16500} />
      </label>
      <label>{t("Reviewed external rights hashes, one per line")}
        <textarea value={externalHashes} onChange={e => setExternalHashes(e.target.value)} maxLength={16500} />
      </label>
      <label>{t("Private rights review reference")}
        <input value={reference} onChange={e => setReference(e.target.value)} required maxLength={80} />
      </label>
      <label className="flex gap-3">
        <input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} required />
        <span>{t("I verified that the recorded consent or external rights cover the AI scoring and its use in this research.")}</span>
      </label>
      <button className="button-primary" disabled={!file || !confirmed}>{t("Import AI scores")}</button>
      {error && <p role="alert">{t(error)}</p>}
      {result && <p role="status">{t("{accepted} scores accepted · {added} new scores saved", {
        accepted: result.accepted, added: result.added,
      })}</p>}
    </form>
  </section>;
}
