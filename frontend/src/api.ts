// Thin client for the Django API (same origin; Vite proxies /api in dev). Session cookie + CSRF header.
import type { MotionCheck, MotionRow, VoiceCheck } from "./motion";
import type { DialogueCounts } from "./recording";

export type Org = { slug: string; name: string };
export type Me = { authenticated: boolean; username: string | null; orgs: Org[] };
export type Project = { slug: string; title: string; org: string; head_revision: number | null; created: string; updated: string };
export type Revision = { number: number; parent: number | null; message: string; author: string; created: string; file_count: number };
export type FileEntry = { path: string; sha256: string };
export type JobStatus = "queued" | "running" | "stuck" | "waiting_approval" | "done" | "failed" | "cancelled";
export type JobEvent = { seq: number; type: string; ts: string; data: Record<string, unknown> };
export type Job = {
  id: string; project: string; type: string; target: string; provider: string; params: Record<string, unknown>;
  status: JobStatus; created_by: string | null; created: string; started: string | null; finished: string | null;
  last_heartbeat: string | null; last_message: string; progress: number | null; cancel_requested: boolean;
  retry_of: string | null; result: Record<string, unknown>; error: string; cost_usd: string; updated: string;
  seconds_since_update: number; events?: JobEvent[];
  /** Estimated Modal spend from its running time and machine (jobs/budget.py): an estimate, labelled as one. */
  compute?: { usd: number; minutes: number; gpus: number; cores: number; gpu_minutes: number };
};

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

function csrfToken(): string {
  return document.cookie.split("; ").find((c) => c.startsWith("csrftoken="))?.split("=")[1] ?? "";
}

export async function api<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, ...rest } = init;
  const method = (rest.method ?? (json !== undefined ? "POST" : "GET")).toUpperCase();
  const headers: Record<string, string> = { Accept: "application/json", ...(rest.headers as Record<string, string>) };
  if (json !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET") headers["X-CSRFToken"] = csrfToken();
  const r = await fetch(`/api${path}`, { ...rest, method, headers, credentials: "same-origin",
    body: json !== undefined ? JSON.stringify(json) : rest.body });
  if (r.status === 204) return undefined as T;
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new ApiError(r.status, (body as { detail?: string }).detail ?? `Request failed (${r.status})`);
  return body as T;
}

export const ensureCsrf = () => api<{ ok: boolean }>("/auth/csrf/");

export type ScriptElement = { type: string; text: string; lint: string[] };
export type DiffOp = { op: "equal" | "insert" | "delete" | "replace"; old: { type: string; text: string }[]; new: { type: string; text: string }[] };
export type ScriptScene = {
  id: string; order: number; heading: string; int_ext: string; location: string; time_of_day: string;
  characters: string[]; change: "first" | "added" | "changed" | "unchanged"; previous_order: number | null;
  diff: DiffOp[]; elements: ScriptElement[];
};
export type ScreenplayImport = {
  id: number; revision: number | null; source: string; origin: "project" | "upload"; title: string; created: string;
  created_by: string | null;
  summary: { scenes: number; elements: number; added: number; changed: number; unchanged: number; moved: number; removed: number; lint: number };
  scenes: ScriptScene[]; removed: { id: string; heading: string; previous_order: number }[];
  characters: { name: string; scenes: number[] }[]; locations: { name: string; scenes: number[] }[];
};

/** Multipart upload (the API client above is JSON-only). */
export async function upload<T>(path: string, form: FormData): Promise<T> {
  const r = await fetch(`/api${path}`, { method: "POST", body: form, credentials: "same-origin",
    headers: { "X-CSRFToken": csrfToken(), Accept: "application/json" } });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new ApiError(r.status, (body as { detail?: string }).detail ?? `Upload failed (${r.status})`);
  return body as T;
}

export type ProdItem = {
  slug: string; name: string; aliases: string[]; blend: string | null; blend_hash: string | null;
  spec: Record<string, unknown>; spec_path: string | null; files: number; target: string; preview: string | null;
  has_inspect: boolean; jobs: { id: string; type: string; status: JobStatus }[]; pending_changes: number;
  in_script?: { cues?: string[]; locations?: string[]; scenes: number[] } | null;
  base?: { type: string; path: string; missing: boolean; updated: boolean };
  /** Characters only: the voice in character.json, what it still needs, and (once a script is imported) its lines
   *  recorded and takes that don't fit (production.dialogue.dialogue_counts, one pass for the whole list). */
  voice?: { kind: string } | null; voice_status?: { ready: boolean; missing: string[] };
  dialogue?: DialogueCounts | null;
  /** Characters with a .blend: their review at a glance (one query for the whole list); null without a .blend. */
  review?: ReviewStatus | null;
};
export type ProdList = {
  kind: "character" | "setting"; items: ProdItem[]; base_models: string[]; spec_fields: string[];
  script: { imported: boolean; source: string | null; missing?: { name: string; scenes: number[] }[];
    proposals?: Proposal[]; dismissed?: { key: string; name: string; by: string | null }[] };
};
/** Something the script needs that the project doesn't have yet, quoted from the script. Nothing exists until approved. */
export type Proposal = {
  key: string; name: string; scenes: number[]; source: "cue" | "action" | "heading"; description: string;
  quotes: { scene: number; text: string }[]; headings?: string[]; times?: string[];
};
export type ChangeItem = {
  id: number; path: string; summary: string; steps: string[]; state: "pending" | "approved" | "rejected" | "conflict";
  preview_before: string; preview_after: string;
  motion_before: string; motion_after: string; motion_state: "" | "rendering" | "ready" | "none" | "failed";
  decided_by: string | null; decided_at: string | null; applied_revision: number | null;
  /** Dolly's automatic review of this proposed version (an agent's fix from a review), against the review that asked for it. */
  review?: ProposalReview | null;
  /** Measurements of the proposed version, report only: the motion check of a body take, and of each motion test. */
  checks?: { motion?: MotionCheck; motion_tests?: Record<string, MotionTest>;
    /** A proposed camera: what's between the lens and the subjects (report only; the camera isn't moved for it). */
    sightlines?: { blocked: string[] };
    /** A lip sync: its M/B/P closures, and the keyed jaw against the take's voice (report only). */
    lipsync?: { closed: number; closures: { frame: number; closed: boolean }[]; max_step: number; voice?: VoiceCheck } };
  /** Motion tests the proposed version adds (a turn, a talk), each filmed: {key: video}. */
  motion_tests?: Record<string, string>;
};
export type MotionTest = { action: string; label: string; about: string; frames: number; motion: MotionCheck };
export type ProposalReview = {
  id: number; state: "rendering" | "reviewing" | "reviewed" | "approved" | "failed"; message: string; error: string;
  fix_of: number | null; target: string; verdict_before?: Verdict | null; verdict_after?: Verdict | null;
  scores: { aspect: string; before: number | null; after: number | null }[];
  issues?: IssueChanges | null;
};
export type ReviewIssue = { aspect: string; severity: "high" | "medium" | "low"; where: string; what: string; fix: string };
/** A review's issues against the previous review (the one it fixes, else the previous version's), matched by aspect
 *  and wording: each issue is still there or new, and the earlier issues it no longer finds are fixed. */
export type IssueChanges = {
  against: number; against_created: string; status: ("still" | "new")[];
  still: { before: ReviewIssue; after: number; similarity: number }[]; fixed: ReviewIssue[];
  counts: { fixed: number; still: number; new: number };
};
export const issueCounts = (c: IssueChanges) =>
  [c.counts.fixed && `${c.counts.fixed} fixed`, c.counts.still && `${c.counts.still} still there`, c.counts.new && `${c.counts.new} new`].filter(Boolean).join(" · ") || "no issues either time";
export type Verdict = "reads_as_human" | "close" | "not_yet";
export const VERDICT: Record<Verdict, string> = { reads_as_human: "Reads as human", close: "Close", not_yet: "Not yet" };
/** A base model's or character's review at a glance (backend production.review.statuses): its latest verdict, whether
 *  the current version is reviewed and approved, the newest version waiting, and the current version's walk. */
export type ReviewStatus = {
  latest_verdict: Verdict | null; latest_review: number | null; current_verdict: Verdict | null; current_review: number | null;
  reviewed_current: boolean; approved_current: boolean; reviews: number; waiting?: { created: string; summary: string } | null;
  /** The current version's walk, measured in its latest review, against the previous version's. */
  walk_motion?: (MotionRow & { review: number }) | null;
  /** How many of the shown review's issues (this version's, else the last) have been there three reviews or more. */
  stubborn?: Stubborn | null;
};
export type Stubborn = { count: number; since: string; versions: number; review: number };
/** The page of a base model's or character's reviews (style/base/adult, characters/viktor), opened at one review. */
export const reviewPage = (slug: string, target: string, id?: number) =>
  `/p/${slug}/${target.startsWith("style/base/") ? target : `${target}/review`}${id ? `?review=${id}` : ""}`;
export type ProjectSettings = { review_proposals: boolean; resolution: [number, number]; fps: number;
  budget_usd: number; gpu_usd_per_hour: number; cpu_usd_per_core_hour: number; script: LinkedScript | null };
/** The Scrivener script a project is written in: found by its Scrivener ID in writing/ on the Mac. */
export type LinkedScript = { id: string; name: string; path: string };
/** "2.39:1" for 1920×804. */
export const aspectLabel = ([w, h]: [number, number]) => `${(w / h).toFixed(2)}:1`;
export type Changeset = { id: number; job: string | null; target: string; summary: string; status: "open" | "closed"; created: string; items: ChangeItem[] };
export const blobUrl = (slug: string, h: string, as?: string) => `/api/projects/${slug}/blob/${h}/${as ? `?as=${as}` : ""}`;
/** For fetch()/three.js loaders: streamed through the API (same origin), not redirected to S3. */
export const blobStreamUrl = (slug: string, h: string) => `/api/projects/${slug}/blob/${h}/?stream=1`;
