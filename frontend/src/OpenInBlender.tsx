import { useState } from "react";
import { ensurePaired, helper, HelperMissing } from "./helperClient";

/** Open a project .blend in desktop Blender through the Dolly helper on this Mac; Save to Dolly (in Blender's
 * sidebar) brings it back as a new revision. */
export default function OpenInBlender({ slug, path, label = "Open in Blender" }: { slug: string; path: string; label?: string }) {
  const [state, setState] = useState<{ busy?: boolean; msg?: string; err?: string }>({});
  const open = async () => {
    setState({ busy: true, msg: "Connecting to the Dolly helper…" });
    try {
      const st = await ensurePaired();
      if (!st.blender) throw new Error("The helper can't find Blender at /Applications/Blender.app (set DOLLY_BLENDER).");
      setState({ busy: true, msg: "Fetching the file and everything it links…" });
      const r = await helper<{ downloaded: number; kept: string | null; your_copy: boolean }>("/open", { project: slug, path });
      setState({ msg: r.your_copy ? "Opened your copy (it has changes you haven't saved to Dolly yet)."
        : `Opening in Blender${r.downloaded ? ` · fetched ${r.downloaded} file${r.downloaded === 1 ? "" : "s"}` : ""}.`
        + (r.kept ? ` Dolly had a newer version, so your unsaved copy was kept as ${r.kept.split("/").pop()}.` : "")
        + " Use Save to Dolly in Blender's sidebar (N → Dolly)." });
    } catch (e) {
      setState({ err: e instanceof HelperMissing ? e.message : (e as Error).message });
    }
  };
  return (
    <span style={{ display: "inline-flex", flexDirection: "column", alignItems: "flex-end", gap: 4, maxWidth: 420 }}>
      <button className="btn" onClick={open} disabled={state.busy}>{state.busy ? "Opening…" : label}</button>
      {state.msg && <span className="muted" style={{ fontSize: 12, textAlign: "right" }}>{state.msg}</span>}
      {state.err && <span className="error" style={{ fontSize: 12, textAlign: "right" }}>{state.err}</span>}
    </span>
  );
}
