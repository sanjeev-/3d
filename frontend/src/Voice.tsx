import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, blobUrl, upload } from "./api";

type Kind = "synthetic" | "recorded" | "converted";
type VoiceSpec = { kind: Kind; provider: string; voice_id: string; recordings: string[]; notes: string };
type VoiceData = {
  voice: VoiceSpec | null; status: { ready: boolean; missing: string[] }; revision: number | null;
  files: { path: string; hash: string | null; name: string }[];
  providers: { name: string; label: string; connected: boolean }[];
};
const KINDS: [Kind, string, string][] = [
  ["synthetic", "Synthetic", "An AI voice says the script's lines as written."],
  ["recorded", "Recorded", "Your own takes, or an actor's."],
  ["converted", "Recorded and converted", "A recording re-voiced by AI into this character's voice, keeping its timing."],
];
const EMPTY: VoiceSpec = { kind: "synthetic", provider: "", voice_id: "", recordings: [], notes: "" };

/** The character's voice (VISION.md: synthetic, recorded, or recorded and converted), kept in character.json. */
export default function Voice({ slug, item }: { slug: string; item: string }) {
  const qc = useQueryClient();
  const key = ["voice", slug, item];
  const q = useQuery({ queryKey: key, queryFn: () => api<VoiceData>(`/projects/${slug}/characters/${item}/voice/`) });
  const [draft, setDraft] = useState<VoiceSpec>(EMPTY);
  useEffect(() => { if (q.data) setDraft(q.data.voice ?? EMPTY); }, [q.data]);
  const done = (d: VoiceData) => { qc.setQueryData(key, d); qc.invalidateQueries({ queryKey: ["prod", slug, "characters"] }); };
  const save = useMutation({ mutationFn: () => api<VoiceData>(`/projects/${slug}/characters/${item}/voice/`, { method: "PUT", json: { voice: draft } }), onSuccess: done });
  const files = useRef<HTMLInputElement>(null);
  const add = useMutation({ mutationFn: (fs: FileList) => { const fd = new FormData(); Array.from(fs).forEach((f) => fd.append("files", f));
    return upload<VoiceData>(`/projects/${slug}/characters/${item}/voice/recordings/`, fd); }, onSuccess: done });
  const remove = useMutation({ mutationFn: (path: string) => api<VoiceData>(`/projects/${slug}/characters/${item}/voice/recordings/remove/`, { json: { path } }), onSuccess: done });
  const d = q.data;
  if (!d) return null;
  const saved = d.voice ?? EMPTY;
  const dirty = JSON.stringify({ ...draft, recordings: saved.recordings }) !== JSON.stringify(saved) || (!d.voice && draft.kind !== EMPTY.kind);
  const usesProvider = draft.kind !== "recorded";
  const usesRecordings = draft.kind !== "synthetic";
  const busy = save.isPending || add.isPending || remove.isPending;
  const err = (save.error || add.error || remove.error) as Error | null;
  return (
    <div className="panel" style={{ padding: 24, marginTop: 24 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 12 }}>
        <h3 style={{ margin: 0 }}>Voice</h3>
        <span className="mono">{d.voice ? (d.status.ready ? "ready" : `needs ${d.status.missing.join(", ")}`) : "not set"}</span>
      </div>
      <div className="voice-kinds" role="radiogroup" aria-label="Kind of voice">
        {KINDS.map(([k, label, help]) => (
          <label key={k} className={`voice-kind${draft.kind === k ? " on" : ""}`}>
            <input type="radio" name={`voice-${item}`} checked={draft.kind === k} onChange={() => setDraft({ ...draft, kind: k })} />
            <span><span className="voice-kind-label">{label}</span> <span className="muted" style={{ fontSize: 13 }}>· {help}</span></span>
          </label>
        ))}
      </div>
      {usesProvider && (
        <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap", marginBottom: 12 }}>
          <span className="label" style={{ margin: 0 }}>PROVIDER</span>
          <select className="select" value={draft.provider} onChange={(e) => setDraft({ ...draft, provider: e.target.value })} aria-label="Voice provider">
            <option value="">Choose…</option>
            {d.providers.map((p) => <option key={p.name} value={p.name}>{p.label}{p.connected ? "" : " (not connected yet)"}</option>)}
          </select>
          <input className="input" style={{ width: 220 }} value={draft.voice_id} placeholder="Voice id at the provider"
            onChange={(e) => setDraft({ ...draft, voice_id: e.target.value })} aria-label="Voice id" />
        </div>
      )}
      {usesRecordings && (
        <div style={{ marginBottom: 12 }}>
          <span className="label">RECORDINGS · {d.files.length}</span>
          {d.files.map((f) => (
            <div key={f.path} className="voice-take">
              <span className="mono" style={{ color: "var(--ink)", minWidth: 0, overflow: "hidden", textOverflow: "ellipsis" }}>{f.name}</span>
              {f.hash && <audio controls preload="none" src={blobUrl(slug, f.hash, f.name.split(".").pop())} />}
              <button className="btn btn-text" disabled={busy} onClick={() => window.confirm(`Remove ${f.name}?`) && remove.mutate(f.path)}>Remove</button>
            </div>
          ))}
          <input ref={files} type="file" accept="audio/*,.wav,.mp3,.m4a,.aac,.aif,.aiff,.flac" multiple hidden
            onChange={(e) => { if (e.target.files?.length) add.mutate(e.target.files); e.target.value = ""; }} />
          <button className="btn btn-secondary btn-small" disabled={busy} onClick={() => files.current?.click()}>{add.isPending ? "Uploading…" : "Add recordings"}</button>
        </div>
      )}
      <label className="field" style={{ marginBottom: 12 }}><span>Notes</span>
        <textarea className="notes" style={{ minHeight: 64 }} value={draft.notes} placeholder="e.g. who recorded the takes, or what the voice should sound like"
          onChange={(e) => setDraft({ ...draft, notes: e.target.value })} /></label>
      {err && <p className="error">{err.message}</p>}
      <div style={{ display: "flex", gap: 12, alignItems: "center" }}>
        <button className="btn btn-secondary btn-small" style={{ flex: "none" }} disabled={!dirty || busy} onClick={() => save.mutate()}>Save voice</button>
        <span className="muted" style={{ fontSize: 13 }}>No voice provider is connected yet, so nothing is generated: this records the choice for dialogue.</span>
      </div>
    </div>
  );
}
