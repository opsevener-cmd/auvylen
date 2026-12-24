"use client";
import Link from "next/link";
import {useCallback, useEffect, useRef, useState} from "react";
import {z} from "zod";
import type {CollectionStudy, StudyAssignment, StudyExport, StudyMember, StudyPhoto, StudyExportRequest} from "@auvylen/contracts";
import {useI18n} from "./i18n/provider";
import {StudyExternalUpload} from "./study-external-import";
import {SignInAgain, needsSignIn} from "./study-sign-in";
import {StudyExternalHumanUpload} from "./study-external-human-import";
import {StudyAIUpload} from "./study-ai-import";
import {ConsentForm} from "./study-consent-form";
import {CustodianSteps, HoldoutEvaluationPanel, HoldoutProgressPanel} from "./study-holdout";
import {accountRequest, csrfToken, requestError} from "@/lib/account-api";
import {loginHref} from "@/lib/safe-next";
import {sendImage, type UploadProgress} from "@/lib/upload";
import {canSeal, ownerHoldoutNext} from "@/lib/study-holdout";
import {studiesPath as base, studySchema, studyStatusSchema, studyPhotoSchema, studyAssignmentSchema, studyExportSchema} from "@/lib/studies-api";

const ok = z.record(z.string(), z.unknown());
const qualitySchema = z.array(z.object({member_id:z.string(),primary_ratings:z.number(),repeat_checks:z.number(),mean_absolute_repeat_difference:z.number().nullable(),automatic_exclusion:z.literal(false)}));
const auditSchema = z.array(z.object({id:z.uuid().optional(),action:z.string(),actor_ref:z.string(),created_at:z.string(),details:z.record(z.string(),z.unknown())}));
const auditLabels: Record<string,string> = {"study.holdout_evaluation_approved":"Holdout evaluation approved","study.holdout_evaluation_renewed":"Holdout approval renewed","study.external_human_import":"External human ratings imported","study.external_import":"External portraits imported","study.consent_accepted":"Consent accepted","study.consent_published":"Consent version published","study.photo_submitted":"Portrait submitted","study.photo_deleted":"Portrait deleted","study.assignment":"Rating assignment created","study.rating_saved":"Rating saved","study.withdraw":"Participant withdrawal","study.governance":"Study governance action","study.member_review":"Participant verification reviewed","study.photo_review":"Portrait reviewed","study.sealed":"Holdout sealed","study.seal_invalidated":"Holdout seal invalidated"};
const statusLabels: Record<string,string> = {DRAFT:"Draft",OPEN:"Collecting",PAUSED:"Paused",CLOSED:"Closed",SEALED:"Sealed",PENDING:"Awaiting review",APPROVED:"Portrait approved",REJECTED:"Portrait rejected"};
const poseLabels: Record<string,string> = {frontal:"Front-facing",left:"Left-facing",right:"Right-facing",other:"Other pose"};
const lightingLabels: Record<string,string> = {diffuse:"Diffuse lighting",side:"Side lighting",low:"Low light",other:"Other lighting"};
const unchecked = () => Array<boolean>(5).fill(false);
const command = () => ({idempotency_key: crypto.randomUUID()});

/** Where a participant is in the four-step flow, and what to do next. */
function ParticipantSteps({current, receipt}: {current: number; receipt?: string}) {
  const {t} = useI18n();
  const steps = ["Choose a study", "Read and accept the consent", "Wait for staff verification", "Upload portraits or rate"];
  const hints = [
    "Pick a study from the list below.",
    "Read the consent below, tick each box and press “Accept this consent version”.",
    "Send the study operator your receipt code. They check your age privately, then this page unlocks. Press “Refresh study status” to check.",
    "You're verified. Use the upload or rating section below.",
  ];
  return <section className="study-panel" aria-labelledby="study-steps-heading">
    <h2 id="study-steps-heading">{t("Your next step")}</h2>
    <ol className="mt-4 space-y-2">{steps.map((label, index) => <li key={label} aria-current={index + 1 === current ? "step" : undefined} className={index + 1 === current ? "font-semibold" : index + 1 < current ? "opacity-60" : ""}>{index + 1 < current ? "✓ " : `${index + 1}. `}{t(label)}</li>)}</ol>
    <p className="mt-4">{t(hints[current - 1])}</p>
    {current === 3 && receipt && <p className="mt-2 break-all">{t("Receipt code")}: <code>{receipt}</code></p>}
  </section>;
}

function StudyImage({endpoint, loaded, failed}: {endpoint: string; loaded?: () => void; failed: (error: Error) => void}) {
  const {t} = useI18n();
  const [source, setSource] = useState("");
  const failure = useRef(failed);
  useEffect(() => {failure.current = failed;}, [failed]);
  useEffect(() => {
    const abort = new AbortController(); let active = true; let url = "";
    fetch(`/api/v1${endpoint}`, {credentials: "same-origin", cache: "no-store", signal: abort.signal}).then(async response => {
      if (!response.ok) throw requestError(endpoint, response.status, await response.text());
      const blob = await response.blob();
      if (active) {url = URL.createObjectURL(blob); setSource(url);}
    }).catch(error => {if (active) failure.current(error instanceof Error ? error : new Error("Service temporarily unavailable."));});
    return () => {active = false; abort.abort(); if (url) URL.revokeObjectURL(url);};
  }, [endpoint]);
  // Authenticated blob only; never a public decorative image or external request.
  // eslint-disable-next-line @next/next/no-img-element
  return source ? <img src={source} alt={t("Private study portrait")} onLoad={loaded} className="study-portrait" /> : <p role="status">{t("Loading private portrait…")}</p>;
}

function MemberApproval({study, member, run}: {study: CollectionStudy; member: StudyMember; run: (action: () => Promise<unknown>) => Promise<void>}) {
  const {t} = useI18n();
  const [reference, setReference] = useState(member.verification_reference ?? "");
  return <div className="study-member"><p className="text-sm break-words">{t(member.role)} · <code>{member.id}</code> · {member.active ? member.approved ? t("Verified") : t("Waiting for verification") : t("Withdrawn")}</p>
    {member.active && member.role !== "custodian" && <form className="mt-3 flex flex-wrap items-end gap-3" onSubmit={e => {e.preventDefault(); void run(() => accountRequest(`${base}/${study.id}/members/${member.id}/review`, ok, {...command(), approved: true, verification_reference: reference}));}}>
      <label className="grow text-sm">{t("Opaque verification reference")}<input value={reference} onChange={e => setReference(e.target.value)} minLength={3} maxLength={80} pattern="[A-Za-z0-9][A-Za-z0-9_.-]{2,79}" required /></label>
      <button className="button-secondary">{t("Verify participation")}</button>
      {member.approved && <button className="button-secondary" type="button" onClick={() => void run(() => accountRequest(`${base}/${study.id}/members/${member.id}/review`, ok, {...command(), approved: false, verification_reference: reference}))}>{t("Suspend study eligibility")}</button>}
    </form>}
  </div>;
}

/** Waiting participants first; filter by the receipt code a participant presents. */
function MemberList({study, run}: {study: CollectionStudy; run: (action: () => Promise<unknown>) => Promise<void>}) {
  const {t} = useI18n();
  const [code, setCode] = useState("");
  const rank = (m: StudyMember) => !m.active ? 2 : m.approved ? 1 : 0;
  const wanted = code.trim().toLowerCase();
  const shown = study.members.filter(m => m.id.includes(wanted)).sort((a, b) => rank(a) - rank(b));
  return <>
    {study.members.length > 1 && <label className="mt-4 block text-sm">{t("Find a receipt code")}<input className="study-search" type="search" value={code} onChange={e => setCode(e.target.value)} /></label>}
    {!shown.length && <p className="mt-4 text-sm" role="status">{t("No participant matches this receipt code.")}</p>}
    {shown.map(m => <MemberApproval key={m.id} study={study} member={m} run={run} />)}
  </>;
}

function Rater({study, failed, saved}: {study: CollectionStudy; failed: (e: unknown) => void; saved: () => void}) {
  const {t} = useI18n();
  const [assignment, setAssignment] = useState<StudyAssignment | null>(null);
  const [score, setScore] = useState<number | null>(null);
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const viewing = useRef("");
  const lock = useRef(false);
  useEffect(() => () => {if (timer.current) clearTimeout(timer.current);}, []);
  async function next() {
    const value = await accountRequest(`${base}/${study.id}/assignments`, studyAssignmentSchema.nullable(), command());
    setScore(null); setReady(false); viewing.current = ""; setAssignment(value);
    if (!value) setNotice("There are no eligible portraits right now. Staff may still be reviewing submissions.");
  }
  const viewed = useCallback(() => {
    if (!assignment || viewing.current === assignment.id) return;
    viewing.current = assignment.id;
    accountRequest(`${base}/${study.id}/assignments/${assignment.id}/view`, studyAssignmentSchema, command()).then(() => {
      if (viewing.current !== assignment.id) return;
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => {if (viewing.current === assignment.id) setReady(true);}, 2100);
    }).catch(failed);
  }, [assignment, study.id, failed]);
  async function work(skip?: boolean) {
    if (lock.current) return;
    lock.current = true; setBusy(true); setNotice("");
    try {
      if (assignment) {
        await accountRequest(`${base}/${study.id}/assignments/${assignment.id}/rating`, ok, {score: skip ? null : score, skip: !!skip});
        setNotice(skip ? "Portrait skipped." : "Your independent rating was saved."); saved();
      }
      await next();
    } catch (e) {failed(e); setAssignment(null); setReady(false);}
    finally {lock.current = false; setBusy(false);}
  }
  return <section className="study-panel" aria-labelledby="study-rating-heading"><h2 id="study-rating-heading">{t("Independent human rating")}</h2>
    <p className="mt-3 text-sm">{t("Rate your response to this photograph, not a person's worth. Other ratings and model predictions are hidden. You may skip; repeated portraits are quality checks, not extra independent votes.")}</p>
    {notice && <p className="mt-4" role="status">{t(notice)}</p>}
    {!assignment ? <button disabled={busy || study.status !== "OPEN"} className="button-primary mt-5" onClick={() => void work()}>{t("Get a portrait to rate")}</button> : <>
      <StudyImage key={assignment.id} endpoint={`${base}/${study.id}/assignments/${assignment.id}/content`} loaded={viewed} failed={failed} />
      <fieldset disabled={busy} className="mt-5"><legend>{t("Choose your personal rating, 1–5")}</legend><div className="study-score-grid mt-3">{[1,2,3,4,5].map(n => <label className={score === n ? "study-score selected" : "study-score"} key={n}><input type="radio" name="study-score" value={n} checked={score === n} onChange={() => setScore(n)} aria-label={t("Rating {score}", {score: n})} /><span>{n}</span></label>)}</div></fieldset>
      <p className="mt-3 text-sm">{t("1 · Much less attractive than average · 3 · About average · 5 · Much more attractive than average")}</p>
      {!ready && <p role="status" className="mt-3 text-sm">{t("Please view the portrait before saving. A minimum viewing time applies.")}</p>}
      <div className="mt-5 flex flex-wrap gap-3"><button className="button-primary" disabled={busy || study.status !== "OPEN" || !ready || score === null} onClick={() => void work(false)}>{t("Save rating and continue")}</button><button className="button-secondary" disabled={busy} onClick={() => void work(true)}>{t("Skip this portrait")}</button></div>
    </>}
  </section>;
}

function PortraitReviewCard({study, p, run, failed, notify}: {study: CollectionStudy; p: StudyPhoto; run: (action: () => Promise<unknown>) => Promise<void>; failed: (e: Error) => void; notify: (message: string) => void}) {
  const {t} = useI18n();
  return <article className="study-photo-card">{p.source_type === "external_dataset" && <p className="text-sm">{t("External dataset portrait")}</p>}{p.review === "REJECTED" ? <p className="text-sm">{t("Rejected portrait access was removed. Submit a new authorized portrait; physical deletion is retried if needed.")}</p> : <StudyImage endpoint={`${base}/${study.id}/photos/${p.id}/content`} failed={failed} />}<p className="mt-3 text-sm">{t(statusLabels[p.review] ?? p.review)} · {t(poseLabels[p.pose] ?? p.pose)} · {t(lightingLabels[p.lighting] ?? p.lighting)} · {t("{count} independent ratings",{count:p.rating_count})}</p>{study.can_manage && p.member_id && <p className="text-sm break-all">{t("Receipt code")}: <code>{p.member_id}</code></p>}{study.can_administer && study.partition === "development" && <p className="text-sm">{t("{external} external human ratings · {ai} AI scores", {external: p.external_human_rating_count ?? 0, ai: p.ai_rating_count ?? 0})}</p>}<div className="mt-3 flex flex-wrap gap-2">{study.can_manage && p.review !== "REJECTED" && (p.source_type === "external_dataset" ? [false] : [true,false]).map(approved=><button key={String(approved)} className="button-secondary" onClick={()=>void run(()=>accountRequest(`${base}/${study.id}/photos/${p.id}/review`,ok,{...command(),approved,reason:approved?"Adult consent, rights and image requirements reviewed":"Submission requires correction or removal"}))}>{approved?t("Approve portrait"):t("Reject portrait")}</button>)}<button className="button-secondary" onClick={()=>{if(confirm(t("Delete this portrait and its ratings? Existing exports will be revoked."))) void run(async()=>{const result=await accountRequest(`${base}/${study.id}/photos/${p.id}/delete`,ok,command());notify(result.cleanup_pending ? "Access revoked. Physical cleanup is queued for the worker." : "Portrait and associated ratings removed; exports revoked.");});}}>{t("Delete portrait")}</button></div></article>;
}

export function StudyWorkspace() {
  const {t, locale} = useI18n();
  const [status, setStatus] = useState<z.infer<typeof studyStatusSchema> | null>(null);
  const [studies, setStudies] = useState<CollectionStudy[]>([]);
  const [study, setStudy] = useState<CollectionStudy | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [title, setTitle] = useState("");
  const [partition, setPartition] = useState<"development" | "holdout">("development");
  const [custodian, setCustodian] = useState("");
  const [real, setReal] = useState(false);
  const [retention, setRetention] = useState(30);
  const [role, setRole] = useState("contributor");
  const [confirmations, setConfirmations] = useState(unchecked());
  const [files, setFiles] = useState<File[]>([]);
  const [pose, setPose] = useState("frontal");
  const [lighting, setLighting] = useState("diffuse");
  const [uploadConsent, setUploadConsent] = useState(false);
  const [progress, setProgress] = useState<UploadProgress | null>(null);
  const [includeAdjusted,setIncludeAdjusted] = useState(false);
  const [includeAI, setIncludeAI] = useState(false);
  const [includeExternal, setIncludeExternal] = useState(false);
  const [includeExternalHuman, setIncludeExternalHuman] = useState(true);
  const [exported, setExported] = useState<StudyExport | null>(null);
  const [quality, setQuality] = useState<z.infer<typeof qualitySchema> | null>(null);
  const [audit, setAudit] = useState<z.infer<typeof auditSchema> | null>(null);
  const [limit, setLimit] = useState(12);
  const [signIn, setSignIn] = useState(false);
  const retry = useRef<{action: () => Promise<unknown>; detail: boolean} | null>(null);
  const selectedId = useRef<string | null>(null);
  const displayedConsent = useRef<string | null>(null);
  const fileInput = useRef<HTMLInputElement | null>(null);
  const key = useRef("");
  const lock = useRef(false);
  const alert = useRef<HTMLParagraphElement | null>(null);
  const failed = useCallback((e: unknown) => setError(e instanceof Error ? e.message : "Service temporarily unavailable."), []);
  useEffect(() => {if (error) alert.current?.focus();}, [error]);
  const refresh = useCallback(async (id?: string) => {
    const list = await accountRequest(base, z.array(studySchema)); setStudies(list);
    if (id) {
      const selected = await accountRequest(`${base}/${id}`, studySchema); if (selectedId.current === id) {
        if (displayedConsent.current !== (selected.consent?.id ?? null)) setConfirmations(unchecked());
        displayedConsent.current=selected.consent?.id ?? null;setStudy(selected);
      }
      const url = new URL(window.location.href); url.searchParams.set("study", id); window.history.replaceState(window.history.state, "", url);
    }
  }, []);
  useEffect(() => {
    let active = true;
    accountRequest(`${base}/status`, studyStatusSchema).then(async value => {
      if (!active) return; setStatus(value);
      {
        const list = await accountRequest(base, z.array(studySchema)); if (!active) return; setStudies(list);
        const id = new URLSearchParams(window.location.search).get("study");
        if (id && z.uuid().safeParse(id).success) {selectedId.current = id; const selected = await accountRequest(`${base}/${id}`, studySchema); if (active && selectedId.current === id) {displayedConsent.current=selected.consent?.id ?? null;setStudy(selected); }}
      }
    }).catch(e => {if (!active) return; if (needsSignIn(e)) setSignIn(true); else failed(e);});
    return () => {active = false;};
  }, [failed]);
  async function run(action: () => Promise<unknown>, detail = true) {
    if (lock.current) return; lock.current = true; setBusy(true); setError(""); setNotice("");
    try {await action(); await refresh(detail ? selectedId.current ?? undefined : undefined); retry.current = null;}
    catch (e) {
      if (needsSignIn(e)) {retry.current = {action, detail}; setSignIn(true);}
      else failed(e);
    } finally {lock.current = false; setBusy(false);}
  }
  function signedIn() {
    setSignIn(false);
    const pending = retry.current; retry.current = null;
    // Repeat the action that needed the sign-in; with nothing pending, reload the page data.
    if (pending) void run(pending.action, pending.detail);
    else window.location.reload();
  }
  function selected(value: CollectionStudy) {
    selectedId.current = value.id; displayedConsent.current=value.consent?.id ?? null; setIncludeAdjusted(false); setIncludeAI(false); setIncludeExternal(false); setIncludeExternalHuman(true);
    setStudy(value); setError(""); setNotice(""); setExported(null); setQuality(null); setAudit(null); setConfirmations(unchecked()); setFiles([]); setProgress(null); key.current = "";
    setRole("contributor");
    const url = new URL(window.location.href); url.searchParams.set("study", value.id); window.history.replaceState(window.history.state, "", url);
  }
  async function create(event: React.FormEvent) {
    event.preventDefault();
    await run(async () => {
      const result = await accountRequest(base, z.object({id: z.uuid()}), {...command(), title, partition, custodian_public_id: custodian || null, fixture_only: !real, retention_days: retention});
      const next = await accountRequest(`${base}/${result.id}`, studySchema); selected(next); setTitle("");
    });
  }
  async function action(name: string) {
    if (!study) return;
    await run(async () => {
      await accountRequest(`${base}/${study.id}/action`, z.object({value: z.string().nullable()}), {...command(), action: name, reason: "Study operator action"});
      setNotice(name === "seal" ? "The holdout was sealed. Its images and labels cannot be exported for development." : "Study action saved.");
    });
  }
  async function accept(event: React.FormEvent) {
    event.preventDefault(); if (!study?.consent) return;
    await run(async () => {
      await accountRequest(`${base}/join`, ok, {study_id: study.id, role: joinRole, consent_id: study.consent!.id,
        consent_sha256: study.consent!.sha256, adult_confirmed: true, voluntary: true,
        understood: true, research_permission: true, fixture_confirmed: study.fixture_only, independence_confirmed: holdoutParticipant});
      setConfirmations(unchecked());
      setNotice(joinRole === "custodian" ? "Your custodian consent is saved. Tell the Owner that collection can open." : stale ? "You accepted the new consent version." : "Your consent receipt is saved. Staff verification is required before upload or rating.");
    });
  }
  async function rateAsOwner() {
    if (!study?.consent) return;
    // The Owner runs the study, so their rater place is verified straight away.
    await run(async () => {
      await accountRequest(`${base}/join`, ok, {study_id: study.id, role: "rater", consent_id: study.consent!.id,
        consent_sha256: study.consent!.sha256, adult_confirmed: true, voluntary: true,
        understood: true, research_permission: true, fixture_confirmed: study.fixture_only});
      setNotice("You can now rate portraits in this study.");
    });
  }
  async function upload(event: React.FormEvent) {
    event.preventDefault(); if (!study || !files.length || !uploadConsent) return;
    await run(async () => {
      // Upload each chosen photo in turn; the confirmation box stays ticked for the session.
      const queue = [...files];
      while (queue.length) {
        key.current ||= crypto.randomUUID();
        await sendImage(`${base}/${study.id}/photos`, queue[0], {idempotency_key: key.current, self_portrait: true, adult_confirmed: true, rights_confirmed: true, fixture_confirmed: study.fixture_only, pose, lighting}, studyPhotoSchema, await csrfToken(), setProgress);
        queue.shift(); key.current = ""; setFiles([...queue]);
      }
      if (fileInput.current) fileInput.current.value = ""; setNotice("Portrait saved privately and waiting for staff review.");
    });
  }
  async function download(path: string, name: string) {
    const response = await fetch(`/api/v1${path}`, {credentials: "same-origin", cache: "no-store"});
    if (!response.ok) throw requestError(path, response.status, await response.text());
    const url = URL.createObjectURL(await response.blob()); const a = document.createElement("a"); a.href = url; a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  const active = study?.memberships.filter(m => m.active) ?? [];
  // A newer consent version must be accepted again, for the same role, before more work.
  const stale = active.find(m => m.consent_current === false);
  const contributor = active.some(m => m.role === "contributor" && m.approved && m.consent_current !== false);
  const rater = active.some(m => m.role === "rater" && m.approved && m.consent_current !== false);
  const joinRole = stale?.role ?? (study?.is_custodian ? "custodian" : role);
  const canAccept = !!study && (study.status === "OPEN" || joinRole === "custodian");
  const holdoutParticipant = study?.partition === "holdout" && joinRole !== "custodian";
  const statements = !study ? [] : ["I confirm I am an adult (18+).", "I read and understood this version and am participating voluntarily.",
    study.partition === "holdout" ? "I authorize the processing, human ratings, model testing and uses described in this exact consent version, including any commercial use it states. I do not authorize public display."
      : "I authorize the processing, human ratings, model training and uses described in this exact consent version, including any commercial use it states. I do not authorize public display.",
    ...(holdoutParticipant ? ["I have not taken part in any earlier Auvylen portrait or rating study and, as far as I know, no photo of me was used in one."] : []),
    ...(study.fixture_only ? ["I confirm this is an authorized test-fixture workflow, not real participant collection."] : [])];
  // Portraits waiting for review come first for whoever reviews them.
  const photos = !study ? [] : study.can_manage ? [...study.photos].sort((a, b) => Number(b.review === "PENDING") - Number(a.review === "PENDING")) : study.photos;
  const waiting = active.find(m => !m.approved);
  const step = !study ? 1 : !active.length || stale ? 2 : waiting && !contributor && !rater ? 3 : 4;
  const pendingMembers = study?.members.filter(m => m.active && !m.approved).length ?? 0;
  const ownerRater = active.some(m => m.role === "rater");
  const ownerNext = !study ? "" : study.partition === "holdout" ? ownerHoldoutNext(study) : !study.consent ? "Next: publish the consent (open “Publish a new consent version” below)."
    : study.status === "DRAFT" || study.status === "PAUSED" ? "Next: press “Open collection”. Anyone signed in can then read the consent and join."
    : study.status === "OPEN" && pendingMembers > 0 ? "Next: verify the participants waiting below (check their age, then enter an opaque reference)."
    : study.status === "OPEN" ? "Collecting. Approve new portraits below; close collection when you have enough ratings."
    : "Collection is closed. Create the private development export below.";
  return <section className="study-workspace" aria-labelledby="study-heading">
    <header className="research-heading"><p className="eyebrow">{t("Voluntary research · private by design")}</p><h1 id="study-heading">{t("Human rating studies")}</h1><p>{t("Contribute an authorized adult self-portrait or independent human ratings. Consumer scoring remains disabled; this workflow collects research evidence, not objective judgments about people.")}</p></header>
    {signIn && <SignInAgain done={signedIn} />}
    {signIn && <p className="mt-3 text-sm"><Link className="underline" href={loginHref(typeof window === "undefined" ? "/research/studies" : `${window.location.pathname}${window.location.search}`)}>{t("Or open the full sign-in page")}</Link></p>}
    {error && <p ref={alert} tabIndex={-1} className="mt-6" role="alert">{t(error)}</p>}
    {notice && <p className="mt-5" role="status">{t(notice)}</p>}
    {!status && !error && <p className="mt-5" role="status">{t("Checking study access…")}</p>}
    {status && !status.enabled && <p className="mt-6">{t("Research collection is disabled. No participant data can be collected.")}</p>}
    {status && status.enabled && !study?.can_administer && (study?.is_custodian ? <CustodianSteps study={study} /> : <ParticipantSteps current={step} receipt={waiting?.id} />)}
    {status && <fieldset disabled={busy || signIn} className="study-controls">
      <section className="study-panel"><h2>{t("Studies")}</h2><p className="mt-3 text-sm">{t("Open studies are listed here. Read the consent, accept it, and wait for staff to check your age. You can withdraw at any time.")}</p>
        <div className="mt-5 flex flex-wrap gap-3">{studies.map(item => <button className="button-secondary" key={item.id} onClick={() => selected(item)} aria-pressed={study?.id === item.id}>{item.title} · {t(statusLabels[item.status] ?? item.status)}</button>)}</div>
        {!studies.length && <p className="mt-4">{t("No study is open right now. Check back later.")}</p>}
      </section>
      {status.owner && status.enabled && <details className="study-panel"><summary>{t("Create an Owner-managed study")}</summary><form className="study-form mt-5" onSubmit={create}>
        <label>{t("Study title")}<input value={title} onChange={e => setTitle(e.target.value)} minLength={3} maxLength={120} required /></label>
        <label>{t("Research partition")}<select value={partition} onChange={e => setPartition(e.target.value as "development" | "holdout")}><option value="development">{t("Development data")}</option><option value="holdout">{t("Independent holdout")}</option></select></label>
        {partition === "holdout" && <label>{t("Independent custodian public account ID")}<input value={custodian} onChange={e => setCustodian(e.target.value)} placeholder="usr_…" required /></label>}
        <label>{t("Portrait retention in days (1–90)")}<input type="number" min={1} max={90} value={retention || ""} onChange={e => setRetention(e.target.valueAsNumber || 0)} required /></label>
        <p className="text-sm">{t("Each portrait is deleted this many days after upload. Allow enough time to recruit, rate and finish the evaluation, and state the same number in the consent. It cannot be changed later.")}</p>
        <label className="flex gap-3"><input type="checkbox" checked={real} onChange={e => setReal(e.target.checked)} disabled={!status.real_collection_enabled} /><span>{t("Approved real collection (requires operator authorization)")}</span></label>
        <p className="text-sm">{t("Partitions and custodians cannot be changed after creation. Holdout contents are unavailable to the Owner and cannot be exported for training.")}</p><button className="button-primary">{t("Create study draft")}</button>
      </form></details>}
      {study && <section aria-labelledby="selected-study-heading"><h2 className="native-section-title" id="selected-study-heading">{study.title}</h2><button className="button-secondary mt-3" onClick={() => void refresh(study.id).catch(failed)}>{t("Refresh study status")}</button><p className="mt-3">{t(study.partition === "holdout" ? "Independent holdout" : "Development data")} · {t(statusLabels[study.status] ?? study.status)} · {study.fixture_only ? t("Authorized fixtures only") : t("Approved real collection")} · {t("Retention: {days} days", {days: study.retention_days})}</p><p className="text-sm mt-2">{t("{photos} portraits · {ratings} primary human ratings", {photos: study.photo_count, ratings: study.rating_count})}</p>{study.can_administer && study.partition === "development" && <p className="text-sm">{t("{external} external human ratings · {ai} AI scores", {external: study.external_human_rating_count ?? 0, ai: study.ai_rating_count ?? 0})}</p>}
        {study.can_administer && status.enabled && <section className="study-panel"><h3>{t("Study governance")}</h3><p className="mt-3 text-sm">{t("Publish the consent, then open collection. Closing cancels pending assignments; reopening revokes old exports.")}</p>
          <p className="mt-4 font-semibold" role="status">{t(ownerNext)}</p><div className="mt-5 flex flex-wrap gap-3">{["open","pause","close"].map(name => <button className="button-secondary" key={name} onClick={() => void action(name)}>{t({open:"Open collection",pause:"Pause collection",close:"Close collection"}[name]!)}</button>)}{study.partition === "development" && study.consent && study.status === "OPEN" && !ownerRater && <button className="button-primary" onClick={() => void rateAsOwner()}>{t("Rate portraits as Owner")}</button>}</div>
          <ConsentForm key={study.id} study={study} run={run} />
        </section>}
        <HoldoutProgressPanel study={study} />
        <HoldoutEvaluationPanel key={`evaluation:${study.id}`} study={study} run={run} />
        {stale && <p className="mt-5 font-semibold" role="status">{t("The consent changed. Read the new version below and accept it again to continue. You can also withdraw.")}</p>}
        {study.consent && <details key={`${study.id}:${study.consent.id}`} className="study-panel" open={study.memberships.length === 0 || !!stale}><summary>{t("Read the exact consent version")}: {study.consent.version}</summary><p className="mt-3 whitespace-pre-wrap">{locale === "zh-CN" ? study.consent.text_zh : study.consent.text_en}</p><p className="mt-4 text-sm">{locale === "zh-CN" ? study.consent.contact_zh : study.consent.contact_en}</p><p className="mt-3 text-xs font-mono break-all">SHA-256 {study.consent.sha256}</p>
          <p className="mt-4 text-sm">{t("Your account stays in one research partition, including after withdrawal. Minimal consent, audit and partition records remain; images and ratings are removed on withdrawal. Previously downloaded copies cannot be recalled.")}</p>
          {!study.memberships.some(m => !m.active) && study.status !== "CLOSED" && study.status !== "SEALED" && <form className="study-form mt-5" onSubmit={accept}>{stale || study.is_custodian ? <p>{t("Participation role")}: {t(joinRole)}</p> : <label>{t("Participation role")}<select value={role} onChange={e => {setRole(e.target.value); setConfirmations(unchecked());}}><option value="contributor">{t("contributor")}</option><option value="rater">{t("rater")}</option></select></label>}
            {statements.map((label,index) => <label className="flex items-start gap-3" key={label}><input type="checkbox" checked={confirmations[index]} onChange={e => setConfirmations(value => value.map((old,i) => i === index ? e.target.checked : old))} /><span>{t(label)}</span></label>)}
            <button className="button-primary" disabled={!status.enabled || !canAccept || !statements.every((_, index) => confirmations[index])}>{t("Accept this consent version")}</button>{!canAccept && <p className="text-sm">{t("You can accept once the study is open for collection.")}</p>}
          </form>}
        </details>}
        {study.memberships.length > 0 && <section className="study-panel"><h3>{t("Your participation and removal controls")}</h3>{study.memberships.map(m => <p className="mt-3 break-all" key={m.id}>{t(m.role)} · {m.active ? m.approved ? t("Verified") : t("Waiting for verification") : t("Withdrawn")} · {t("Receipt code")}: <code>{m.id}</code></p>)}<div className="mt-5 flex flex-wrap gap-3"><button className="button-secondary" onClick={() => void run(async () => {const result = await accountRequest(`${base}/${study.id}/receipts`, z.array(z.unknown())); const a = document.createElement("a"); const url = URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:"application/json"})); a.href=url;a.download="study-consent-receipts.json";a.click();setTimeout(() => URL.revokeObjectURL(url),1000);})}>{t("Download my consent receipts")}</button><button className="button-secondary" onClick={() => {if (confirm(t("Withdraw from this study and delete your portraits and ratings? Exports will be revoked. Your account and Credits remain unchanged."))) void run(async () => {const result = await accountRequest(`${base}/${study.id}/withdraw`,ok,command()); setNotice(result.cleanup_pending ? "Participation withdrawn and access revoked. Physical cleanup is queued for the worker; contact the operator if it does not finish." : "Participation withdrawn. Your portraits and ratings were removed and exports revoked.");});}}>{t("Withdraw and delete my study data")}</button></div></section>}
        {status.enabled && contributor && <form className="study-panel study-form" onSubmit={upload}><h3>{t("Submit your authorized adult portrait")}</h3><p className="text-sm">{t("JPEG or PNG, up to 4 MiB and 4096 pixels. The stored derivative removes metadata. Staff check consent and technical quality before raters can see it.")}</p><label>{t("Your own adult portrait")}<input ref={fileInput} type="file" multiple accept="image/jpeg,image/png" disabled={study.status !== "OPEN"} onChange={e => {setFiles(Array.from(e.target.files ?? []).slice(0, 5));key.current="";setProgress(null);}} /></label>{files.length > 1 && <p className="text-sm">{t("{count} photos selected", {count: files.length})}</p>}
          <label>{t("Capture pose")}<select value={pose} onChange={e=>setPose(e.target.value)}>{["frontal","left","right","other"].map(v=><option key={v} value={v}>{t(poseLabels[v])}</option>)}</select></label><label>{t("Capture lighting")}<select value={lighting} onChange={e=>setLighting(e.target.value)}>{["diffuse","side","low","other"].map(v=><option key={v} value={v}>{t(lightingLabels[v])}</option>)}</select></label><label className="flex gap-3"><input type="checkbox" checked={uploadConsent} onChange={e=>setUploadConsent(e.target.checked)} /><span>{t("This is my own adult portrait, or an authorized generated test fixture in a fixture study. I hold the necessary photograph rights.")}</span></label><button className="button-primary" disabled={!files.length || !uploadConsent || study.status !== "OPEN"}>{t("Upload portrait for review")}</button>
          {progress && <p role="status">{progress.stage === "uploading" ? progress.percent === undefined ? t("Uploading image…") : t("Uploading {percent}%",{percent:progress.percent}) : progress.stage === "saved" ? t("Portrait saved privately and waiting for staff review.") : t("Processing image")}</p>}
        </form>}
        {status.enabled && rater && <Rater key={`${study.id}:${study.consent?.id}`} study={study} failed={failed} saved={() => setNotice("Your independent rating was saved.")} />}
        {status.enabled && (study.can_manage || study.photos.length > 0) && <section className="study-panel"><h3>{t("Private portrait review")}</h3><p className="mt-3 text-sm">{t("Approval requires verified adult consent and source rights; do not infer age from appearance. Reject or remove unsuitable submissions without assigning an aesthetic score.")}</p><div className="study-photo-grid mt-5">{photos.slice(0,limit).map(p=><PortraitReviewCard key={p.id} study={study} p={p} run={run} failed={failed} notify={setNotice}/>)}</div>{study.photos.length>limit&&<button className="button-secondary mt-5" onClick={()=>setLimit(v=>v+12)}>{t("Show more portraits")}</button>}</section>}
        {status.enabled && study.can_manage && <section className="study-panel"><h3>{t("Participant verification and quality review")}</h3><p className="mt-3 text-sm">{t("Participants present their receipt code. Verify adulthood, consent, independence and portrait ownership using the approved process. Enter an opaque proof reference, never a name, email or identity document. Reuse the same reference for the same person across studies. Unusual ratings are not automatic grounds for exclusion.")}</p>{study.partition==="holdout"&&<p className="mt-3 text-sm">{t("Also ask whether this person took part in, or was pictured in, any earlier Auvylen study. The system cannot detect people pictured in photos that someone else uploaded. If they were, or you are unsure, do not verify them.")}</p>}<MemberList key={study.id} study={study} run={run}/><div className="mt-5 flex flex-wrap gap-3"><button className="button-secondary" onClick={()=>void run(async()=>setQuality(await accountRequest(`${base}/${study.id}/quality`,qualitySchema)))}>{t("Review repeat-check quality")}</button><button className="button-secondary" onClick={()=>void run(async()=>setAudit(await accountRequest(`${base}/${study.id}/audit`,auditSchema)))}>{t("Review study audit")}</button>{study.partition==="holdout"&&<button className="button-secondary" disabled={!canSeal(study)} onClick={()=>{if(confirm(t("Seal this holdout permanently? Collection can never reopen."))) void action("seal");}}>{t("Seal closed holdout")}</button>}</div>{quality&&<div className="mt-5 overflow-x-auto"><table className="w-full text-left text-sm"><thead><tr><th>{t("Receipt code")}</th><th>{t("Primary ratings")}</th><th>{t("Repeat checks")}</th><th>{t("Mean repeat difference")}</th></tr></thead><tbody>{quality.map(row=><tr key={row.member_id}><td className="max-w-32 break-all">{row.member_id}</td><td>{row.primary_ratings}</td><td>{row.repeat_checks}</td><td>{row.mean_absolute_repeat_difference===null?t("Not enough repeat checks"):row.mean_absolute_repeat_difference.toFixed(2)}</td></tr>)}</tbody></table><p className="mt-3">{t("Quality signals require manual review. They do not automatically exclude unusual preferences.")}</p></div>}{audit&&<div className="mt-5 overflow-x-auto"><table className="w-full text-left text-sm"><thead><tr><th>{t("Time")}</th><th>{t("Study action")}</th><th>{t("Pseudonymous actor")}</th></tr></thead><tbody>{audit.map((row,index)=><tr key={index}><td>{new Date(row.created_at).toLocaleString(locale)}</td><td>{t(auditLabels[row.action]??row.action)}{row.id && ["study.holdout_evaluation_approved","study.holdout_evaluation_renewed"].includes(row.action) && <code className="block break-all">{row.id}</code>}</td><td><code>{row.actor_ref.slice(0,12)}</code></td></tr>)}</tbody></table></div>}</section>}
        {study.seal_sha256&&<div className="study-panel"><h3>{t("Frozen holdout commitment")}</h3><p className="mt-3 font-mono break-all text-xs">{study.seal_sha256}</p><p className="mt-3 text-sm">{t("No holdout labels or portraits are available to development exports. Withdrawal invalidates this seal; it cannot silently define a replacement test set.")}</p></div>}
        {status.enabled && status.external_import_enabled && study.can_administer
          && study.partition === "development" && study.status !== "DRAFT" &&
          <StudyExternalUpload key={`external:${study.id}`} studyId={study.id} run={run}
            imported={() => setExported(null)} />}
        {status.enabled && status.ai_import_enabled && study.can_administer
          && study.partition === "development" && study.status !== "DRAFT"
          && (study.fixture_only || status.real_collection_enabled) &&
          <StudyAIUpload key={study.id} studyId={study.id} run={run} download={download}
            imported={() => setExported(null)} />}
        {status.enabled && status.ai_import_enabled && study.can_administer
          && study.partition === "development" && study.status !== "DRAFT"
          && (study.fixture_only || status.real_collection_enabled) &&
          <StudyExternalHumanUpload key={`human:${study.id}`} studyId={study.id} run={run} busy={busy}
            imported={() => setExported(null)} />}
        {status.enabled && study.can_administer && study.partition === "development" &&
          <section className="study-panel">
            <h3>{t("Secure development export")}</h3>
            <p className="mt-3 text-sm">{t("Close collection first. Only approved portraits with at least {count} independently verified primary ratings are included. Consistency repeats are excluded. Exports expire after 24 hours and are revoked by withdrawal or changed eligibility. Validate live status immediately before every training use; already downloaded files cannot be recalled.", {count: status.export_min_raters})}</p>
            <label className="mt-4 flex gap-3">
              <input type="checkbox" checked={includeAdjusted} onChange={e => setIncludeAdjusted(e.target.checked)} />
              <span>{t("Include exploratory rater adjustment. It uses all development labels and is not valid for ordinary held-out evaluation.")}</span>
            </label>
            {status.ai_import_enabled && <label className="mt-4 flex gap-3">
              <input type="checkbox" checked={includeAI} onChange={e => setIncludeAI(e.target.checked)} />
              <span>{t("Include a research CSV with human and AI scores labelled by source.")}</span>
            </label>}
            {status.external_import_enabled && <label className="mt-4 flex gap-3">
              <input type="checkbox" checked={includeExternal} onChange={e => setIncludeExternal(e.target.checked)} />
              <span>{t("Include external research portraits and source labels.")}</span>
            </label>}
            <label className="mt-4 flex gap-3">
              <input type="checkbox" checked={includeExternalHuman} onChange={e => setIncludeExternalHuman(e.target.checked)} />
              <span>{t("Include external human ratings for exported portraits in a separate research CSV.")}</span>
            </label>
            <p className="text-sm mt-3">{t("Browser archives contain labels and consent metadata only. The private operator CLI materializes hash-verified portraits after checking live revocation.")}</p>
            <button className="button-primary mt-5" disabled={study.status !== "CLOSED"} onClick={() => {
              const body: StudyExportRequest = {...command(), include_adjusted: includeAdjusted, include_ai: includeAI, include_external: includeExternal, include_external_human: includeExternalHuman};
              void run(async () => setExported(await accountRequest(`${base}/${study.id}/exports`, studyExportSchema, body)));
            }}>{t("Create private development export")}</button>
            {exported && <div className="mt-4">
              <p>{t("{images} images · {subjects} subjects", {images: exported.images, subjects: exported.subjects})}</p>
              <code className="block break-all text-xs mt-2">{exported.sha256}</code>
              <button className="button-secondary mt-4" onClick={() => void run(
                () => download(`${base}/${study.id}/exports/${exported.id}/content`, `auvylen-development-${exported.id}.zip`),
              )}>{t("Download verified private archive")}</button>
            </div>}
          </section>}
      </section>}
    </fieldset>}
  </section>;
}
