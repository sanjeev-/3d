import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, blobUrl } from "./api";

type Version = { hash: string; revision: number; created: string; author: string; message: string; current: boolean;
  preview: string | null; verdict: "reads_as_human" | "close" | "not_yet" | null; approved: boolean; review: number | null };
const VERDICT = { reads_as_human: "reads as human", close: "close", not_yet: "not yet" };

/** The last 10 versions of a file (every version is kept); preview any, restore any (restoring is a new revision). */
export default function Versions({ slug, path, previews = true }: { slug: string; path: string; previews?: boolean }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["versions", slug, path], queryFn: () => api<{ versions: Version[] }>(`/projects/${slug}/versions/?path=${encodeURIComponent(path)}`),
    refetchInterval: 15000 });
  const restore = useMutation({ mutationFn: (hash: string) => api(`/projects/${slug}/versions/restore/`, { json: { path, hash } }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["versions", slug, path] }); qc.invalidateQueries(); } });
  const preview = useMutation({ mutationFn: (hash: string) => api(`/projects/${slug}/versions/preview/`, { json: { path, hash } }) });
  const vs = q.data?.versions ?? [];
  if (!vs.length) return null;
  return (
    <section className="panel" style={{ padding: 16, marginTop: 24 }}>
      <span className="label">VERSIONS · LAST {vs.length}</span>
      <p className="muted" style={{ fontSize: 13, marginTop: 0 }}>Every version is kept. Restoring one makes it current again as a new revision, so you can always switch back.</p>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(170px, 1fr))", gap: 10 }}>
        {vs.map((v, i) => (
          <div key={v.hash + v.revision} className="version-card" style={{ outline: v.current ? "2px solid var(--ink)" : undefined }}>
            {v.preview ? <img src={blobUrl(slug, v.preview, "png")} alt={`Version from revision ${v.revision}`} />
              : <div className="version-empty">{previews ? <button className="btn btn-text" style={{ fontSize: 12 }} disabled={preview.isPending}
                  onClick={() => preview.mutate(v.hash)}>Render preview</button> : <span className="muted" style={{ fontSize: 12 }}>no preview</span>}</div>}
            <div style={{ fontSize: 12, marginTop: 6 }}>
              <div style={{ color: "var(--ink)", fontWeight: 600 }}>{v.current ? "Current" : i === 0 ? "Latest" : `rev ${v.revision}`}
                {v.approved && <span className="chip" style={{ marginLeft: 6, fontSize: 11 }}><span className="dot ink" />approved</span>}</div>
              <div className="muted">{new Date(v.created).toLocaleString()} · {v.author}</div>
              <div className="muted" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={v.message}>{v.message}</div>
              {v.verdict && <div className="mono" style={{ fontSize: 11 }}>review: {VERDICT[v.verdict]}</div>}
            </div>
            {!v.current && <button className="btn btn-text" style={{ fontSize: 12, padding: 0, minHeight: 28 }} disabled={restore.isPending}
              onClick={() => window.confirm("Make this version current again? (It's a new revision; you can switch back.)") && restore.mutate(v.hash)}>Restore</button>}
          </div>
        ))}
      </div>
      {((restore.error ?? preview.error) as Error | null) && <p className="error">{((restore.error ?? preview.error) as Error).message}</p>}
    </section>
  );
}
