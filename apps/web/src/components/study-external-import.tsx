"use client";

import {useState, type FormEvent} from "react";
import type {StudyExternalImportResult} from "@auvylen/contracts";
import {csrfToken, requestError} from "@/lib/account-api";
import {studiesPath, studyAIReference, studyExternalImportSchema} from "@/lib/studies-api";
import {useI18n} from "./i18n/provider";

export function StudyExternalUpload({studyId, run, imported}: {
  studyId: string;
  run: (action: () => Promise<unknown>) => Promise<void>;
  imported: () => void;
}) {
  const {t} = useI18n();
  const [pictures, setPictures] = useState<File[]>([]);
  const [manifest, setManifest] = useState<File | null>(null);
  const [reference, setReference] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [result, setResult] = useState<StudyExternalImportResult | null>(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState("");
  const zip = pictures.length === 1 && pictures[0].name.toLowerCase().endsWith(".zip");

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    if (!studyAIReference.test(reference.trim()) || !confirmed) {
      setError("Confirm the research rights and enter a private review reference.");
      return;
    }
    if (!pictures.length || (!zip && !manifest) || pictures.length > 100
      || (!zip && pictures.some(file => !/\.jpe?g$/i.test(file.name)))) {
      setError("Choose one ZIP or up to 100 JPGs with a manifest.");
      return;
    }
    const body = new FormData();
    body.set("review", JSON.stringify({review_reference: reference.trim(), rights_confirmed: true}));
    for (const file of pictures) body.append(zip ? "archive" : "photos", file);
    if (manifest) body.set("manifest", manifest);
    setResult(null);
    const path = `${studiesPath}/${studyId}/external-imports`;
    void run(async () => {
      setUploading(true);
      let saved: StudyExternalImportResult;
      try {
        const response = await fetch(`/api/v1${path}`, {
          method: "POST", credentials: "same-origin", cache: "no-store", body,
          headers: {"X-CSRF-Token": await csrfToken()}, signal: AbortSignal.timeout(300000),
        });
        if (response.status === 413) throw new Error(t("The server rejected the upload size. Check the 200 MiB request limit and active Caddy configuration."));
        if ([500, 502, 504].includes(response.status)) {
          throw new Error(t("Import service error (HTTP {status}). Check proxy and API logs. Refresh counts before retrying.", {status: response.status}));
        }
        if (!response.ok) throw requestError(path, response.status, await response.text());
        const parsed = studyExternalImportSchema.safeParse(await response.json());
        if (!parsed.success) throw new Error(t("The server returned an invalid import receipt. Refresh study counts before retrying."));
        saved = parsed.data;
      } catch (cause) {
        if (cause instanceof TypeError) throw new Error(t("Upload interrupted. Check the connection and the Caddy upload limit, then refresh study counts before retrying."));
        if (cause instanceof DOMException && cause.name === "TimeoutError") {
          throw new Error(t("The upload exceeded five minutes. Refresh study counts before retrying."));
        }
        if (cause instanceof SyntaxError) throw new Error(t("The server returned an invalid import receipt. Refresh study counts before retrying."));
        throw cause;
      } finally {
        setUploading(false);
      }
      setResult(saved);
      if (saved.imported) imported();
    });
  }

  function downloadMapping() {
    if (!result) return;
    const payload = new Blob([JSON.stringify(result, null, 2)], {type: "application/json"});
    const url = URL.createObjectURL(payload);
    const link = document.createElement("a");
    link.href = url;
    link.download = `external-portrait-map-${result.batch_id}.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return <section className="study-panel" aria-labelledby="study-external-heading">
    <h3 id="study-external-heading">{t("Import external dataset portraits")}</h3>
    <p className="mt-3 text-sm">{t("Upload one ZIP with a manifest, or select JPGs and a separate CSV or JSON manifest.")}</p>
    <form className="study-form mt-4" onSubmit={submit}>
      <label>{t("ZIP or JPG portraits")}
        <input type="file" accept=".zip,.jpg,.jpeg" multiple required
          onChange={event => {setPictures(Array.from(event.target.files ?? [])); setResult(null);}} />
      </label>
      <label>{t("Manifest CSV or JSON")}
        <input type="file" accept=".csv,.json" required={!zip}
          onChange={event => setManifest(event.target.files?.[0] ?? null)} />
      </label>
      <label>{t("Private rights review reference")}
        <input value={reference} onChange={event => setReference(event.target.value)} maxLength={80} required />
      </label>
      <label className="flex gap-3">
        <input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} required />
        <span>{t("I verified the subjects are adults and the licence and consent cover this external research use and the supplied labels.")}</span>
      </label>
      <button className="button-primary" disabled={uploading || !pictures.length || (!zip && !manifest) || !confirmed}>
        {t("Import reviewed portraits")}
      </button>
      {uploading && <p role="status">{t("Uploading and validating portraits…")}</p>}
      {error && <p role="alert">{t(error)}</p>}
      {result && <div>
        <p role="status">{t("{imported} imported · {existing} already present · {rejected} rejected", {
          imported: result.imported, existing: result.existing, rejected: result.rejected,
        })}</p>
        <button type="button" className="button-secondary mt-3" onClick={downloadMapping}>
          {t("Download filename to photo ID mapping")}
        </button>
        {result.rejected > 0 && <ul className="mt-3 text-sm">
          {result.rows.filter(row => row.status === "rejected").map((row, index) =>
            <li className="break-all" key={index}>{row.filename} · {row.reason}</li>,
          )}
        </ul>}
      </div>}
    </form>
  </section>;
}
