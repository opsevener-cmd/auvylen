"use client";

import {useEffect, useRef, useState, type FormEvent} from "react";
import type {StudyExternalImportResult} from "@auvylen/contracts";
import {AccountError, accountRequest, csrfToken, requestError} from "@/lib/account-api";
import {studiesPath, studyAIReference, studyErrors, studyExternalImportSchema, studyExternalPreflightSchema} from "@/lib/studies-api";
import {useI18n} from "./i18n/provider";
import {SignInAgain, needsSignIn} from "./study-sign-in";

/** Reads a few bytes of each file, so an unreadable selection fails before the upload. */
async function readable(files: File[]): Promise<boolean> {
  try {
    for (const file of files) {
      await file.slice(0, 4).arrayBuffer();
      await file.slice(Math.max(0, file.size - 4)).arrayBuffer();
    }
    return true;
  } catch {
    return false;
  }
}

async function zipSignature(file: File): Promise<boolean> {
  const head = new Uint8Array(await file.slice(0, 4).arrayBuffer());
  return head[0] === 0x50 && head[1] === 0x4b && head[2] === 0x03 && head[3] === 0x04;
}

type Attempt = {body: FormData; selected: File[]; zip: boolean};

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
  // The attempt waiting for a fresh Owner sign-in, repeated as is once it succeeds.
  const [signIn, setSignIn] = useState<Attempt | null>(null);
  const alert = useRef<HTMLParagraphElement | null>(null);
  const receipt = useRef<HTMLDivElement | null>(null);
  useEffect(() => {if (error) {alert.current?.scrollIntoView({block: "center"}); alert.current?.focus({preventScroll: true});}}, [error]);
  useEffect(() => {if (result) receipt.current?.scrollIntoView({block: "center"});}, [result]);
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
    void start({body, selected: manifest ? [...pictures, manifest] : pictures, zip});
  }

  /**
   * One import attempt. Every outcome is shown in this panel: the receipt, an error with its
   * HTTP status (or "no HTTP status"), or the sign-in prompt, which then repeats the attempt.
   * The page-level run() only serialises actions and refreshes the study counts afterwards.
   */
  async function start(attempt: Attempt) {
    let started = false;
    setError(""); setSignIn(null);
    await run(async () => {
      started = true;
      setUploading(true);
      try {
        const saved = await send(attempt);
        setResult(saved);
        if (saved.imported) imported();
      } catch (cause) {
        // A stale Owner sign-in is confirmed here, next to the form. A signed-out session
        // goes to the page-level prompt, which also reloads the page data and retries.
        if (cause instanceof AccountError && cause.status === 401) throw cause;
        if (needsSignIn(cause)) {setSignIn(attempt); return;}
        setError(cause instanceof Error && cause.message ? cause.message
          : t("The import stopped without a server answer. Refresh study counts before retrying."));
      } finally {
        setUploading(false);
      }
    });
    if (!started) setError(t("Another study action is still running. Wait for it to finish, then import again."));
  }

  async function send({body, selected, zip: archive}: Attempt): Promise<StudyExternalImportResult> {
    // A file the browser cannot read (for example an iPad cloud file that is not on the
    // device) otherwise fails inside fetch and looks like a network interruption.
    if (!(await readable(selected))) {
      throw new Error(t("This browser could not read a selected file. Save the files on this device, select them again and retry."));
    }
    if (archive && !(await zipSignature(selected[0]))) throw new Error(t("The selected file is not a ZIP archive."));
    const path = `${studiesPath}/${studyId}/external-imports`;
    // Sign-in, permission and study-state checks run before the large upload.
    const limits = await accountRequest(`${path}/preflight`, studyExternalPreflightSchema, {});
    if (selected.reduce((total, file) => total + file.size, 0) > limits.max_request_bytes) {
      throw new Error(t(studyErrors.study_external_size));
    }
    return upload(path, body);
  }

  async function upload(path: string, body: FormData): Promise<StudyExternalImportResult> {
    let response: Response;
    try {
      response = await fetch(`/api/v1${path}`, {
        method: "POST", credentials: "same-origin", cache: "no-store", body,
        headers: {"X-CSRF-Token": await csrfToken()}, signal: AbortSignal.timeout(300000),
      });
    } catch (cause) {
      if (cause instanceof AccountError) throw cause;
      if (cause instanceof DOMException && cause.name === "TimeoutError") {
        throw new Error(t("The upload exceeded five minutes. Refresh study counts before retrying."));
      }
      throw new Error(t("The connection closed before the server answered (no HTTP status). The server checks passed just before the upload, so this was a network or proxy interruption, not a manifest problem. Refresh study counts before retrying."));
    }
    // FastAPI sets X-Request-ID on every answer; Caddy's own errors (413, 502) have none.
    const request = response.headers.get("x-request-id");
    let text: string;
    try {text = await response.text();} catch {
      throw new Error(t("The server answered HTTP {status}, but the response was cut off. Refresh study counts before retrying.", {status: response.status}));
    }
    if (!response.ok) {
      const mapped = requestError(path, response.status, text);
      // Keep the sign-in prompt and retry flow for an expired or stale Owner session.
      if (response.status === 401 || mapped.message === studyErrors.study_fresh_signin) throw mapped;
      const message = response.status === 413 && !request
        ? t("The proxy rejected the upload size. Check the 200 MiB request limit and the running Caddy configuration.")
        : t(mapped.message);
      const source = request ? t("API request ID {request}", {request}) : t("answered by the proxy, not the API");
      throw new AccountError(response.status, t("{message} (HTTP {status}, {source})", {message, status: response.status, source}));
    }
    let payload: unknown = null;
    try {payload = JSON.parse(text);} catch {/* An unparsable receipt is reported below. */}
    const parsed = studyExternalImportSchema.safeParse(payload);
    if (!parsed.success) throw new Error(t("The server returned an invalid import receipt. Refresh study counts before retrying."));
    return parsed.data;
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
      <button className="button-primary" disabled={uploading || !!signIn || !pictures.length || (!zip && !manifest) || !confirmed}>
        {t("Import reviewed portraits")}
      </button>
      {uploading && <p role="status">{t("Uploading and validating portraits…")}</p>}
      {error && <p ref={alert} tabIndex={-1} role="alert">{t(error)}</p>}
      {result && <div ref={receipt}>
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
    {signIn && <SignInAgain done={() => {const attempt = signIn; setSignIn(null); void start(attempt);}} />}
  </section>;
}
