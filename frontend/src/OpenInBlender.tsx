import { useState } from "react";
import { api } from "./api";

const HELPER = "http://127.0.0.1:7788";

async function helper<T>(path: string, body?: unknown): Promise<T> {
  const r = await fetch(HELPER + path, body === undefined ? { method: "GET" }
    : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error((j as { detail?: string }).detail ?? `Helper error ${r.status}`);
  return j as T;
}

type Status = { ok: boolean; paired: boolean; user: string | null; blender: boolean };

/** Open a project .blend in desktop Blender through the Dolly helper on this Mac; Save to Dolly (in Blender's
 * sidebar) brings it back as a new revision. */
export default function OpenInBlender({ slug, path, label = "Open in Blender" }: { slug: string; path: string; label?: string }) {
  const [state, setState] = useState<{ busy?: boolean; msg?: string; err?: string; help?: boolean }>({});
  const open = async () => {
    setState({ busy: true, msg: "Finding the Dolly helper…" });
    let st: Status;
    try {
      st = await helper<Status>("/status");
    } catch {
      setState({ help: true });
      return;
    }
    try {
      const me = await api<{ username: string }>("/auth/me/").catch(() => null);
      if (!st.paired || (me && st.user !== me.username)) {
        setState({ busy: true, msg: "Pairing this Mac with Dolly…" });
        const t = await api<{ token: string; api: string; user: string }>("/helper/pair/", { json: {} });
        await helper("/pair", t);
      }
      if (!st.blender) throw new Error("The helper can't find Blender at /Applications/Blender.app (set DOLLY_BLENDER).");
      setState({ busy: true, msg: "Fetching the file and everything it links…" });
      const r = await helper<{ downloaded: number; kept: string | null; your_copy: boolean }>("/open", { project: slug, path });
      setState({ msg: r.your_copy ? "Opened your copy (it has changes you haven't saved to Dolly yet)."
        : `Opening in Blender${r.downloaded ? ` · fetched ${r.downloaded} file${r.downloaded === 1 ? "" : "s"}` : ""}.`
        + (r.kept ? ` Dolly had a newer version, so your unsaved copy was kept as ${r.kept.split("/").pop()}.` : "")
        + " Use Save to Dolly in Blender's sidebar (N → Dolly)." });
    } catch (e) {
      setState({ err: (e as Error).message });
    }
  };
  return (
    <span style={{ display: "inline-flex", flexDirection: "column", alignItems: "flex-end", gap: 4, maxWidth: 420 }}>
      <button className="btn" onClick={open} disabled={state.busy}>{state.busy ? "Opening…" : label}</button>
      {state.msg && <span className="muted" style={{ fontSize: 12, textAlign: "right" }}>{state.msg}</span>}
      {state.err && <span className="error" style={{ fontSize: 12, textAlign: "right" }}>{state.err}</span>}
      {state.help && <span className="muted" style={{ fontSize: 12, textAlign: "right" }}>
        The Dolly helper isn't running on this Mac. Start it with <code>tools/dolly-helper</code> (tools/dolly-dev starts it too), then try again.</span>}
    </span>
  );
}
