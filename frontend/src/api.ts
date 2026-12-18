// Thin client for the Django API (same origin; Vite proxies /api in dev). Session cookie + CSRF header.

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
export type Beat = { key: string; name: string; description: string; notes: string; scenes: string[] };
export type BeatSheet = { framework: string; beats: Beat[]; updated: string | null };
export type Frameworks = Record<string, { name: string; beats: { key: string; name: string; description: string }[] }>;

/** Multipart upload (the API client above is JSON-only). */
export async function upload<T>(path: string, form: FormData): Promise<T> {
  const r = await fetch(`/api${path}`, { method: "POST", body: form, credentials: "same-origin",
    headers: { "X-CSRFToken": csrfToken(), Accept: "application/json" } });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new ApiError(r.status, (body as { detail?: string }).detail ?? `Upload failed (${r.status})`);
  return body as T;
}
