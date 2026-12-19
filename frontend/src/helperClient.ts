import { api } from "./api";

// The Dolly helper on this Mac (tools/dolly-helper, started by tools/dolly-dev): Open in Blender, Export to Resolve.
export const HELPER = "http://127.0.0.1:7788";
export class HelperMissing extends Error {}

export async function helper<T>(path: string, body?: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch(HELPER + path, body === undefined ? { method: "GET" }
      : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch {
    throw new HelperMissing("The Dolly helper isn't running on this Mac. Start it with tools/dolly-helper (tools/dolly-dev starts it too).");
  }
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error((j as { detail?: string }).detail ?? `Helper error ${r.status}`);
  return j as T;
}

/** Make sure the helper is paired with the person using this page (a token it keeps on this Mac). */
export async function ensurePaired(): Promise<{ blender: boolean }> {
  const st = await helper<{ paired: boolean; user: string | null; blender: boolean }>("/status");
  const me = await api<{ username: string }>("/auth/me/").catch(() => null);
  if (!st.paired || (me && st.user !== me.username)) {
    const t = await api<{ token: string; api: string; user: string }>("/helper/pair/", { json: {} });
    await helper("/pair", t);
  }
  return st;
}
