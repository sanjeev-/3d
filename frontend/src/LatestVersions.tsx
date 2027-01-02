import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, blobUrl, VERDICT, type Verdict } from "./api";
import { okToSpend, useBudget } from "./budget";

type Brief = { id: number; created: string; verdict: Verdict | null; summary: string; scores: Record<string, number>; done: boolean } | null;
export type LatestData = {
  target: string; pending: number;
  approved: { blend_hash: string; revision: number | null; since: string | null; review: Brief; look_approved: boolean } | null;
  latest: { item: number; changeset: number; created: string; blend_hash: string; summary: string; upgrade: string | null; stale: boolean; picked?: "best" | "newest";
    preview_after: string; review: Brief } | null;
};
type RefreshRow = { target: string; upgrade: string; started?: boolean; reason?: string };

const day = (s: string | null) => (s ? new Date(s).toLocaleDateString(undefined, { month: "short", day: "numeric" }) : "");
const mean = (s: Record<string, number>) => { const v = Object.values(s); return v.length ? (v.reduce((a, b) => a + b, 0) / v.length).toFixed(1) : null; };

function Verdictline({ b }: { b: Brief }) {
  if (!b) return <span className="muted" style={{ fontSize: 13 }}>Not reviewed yet</span>;
  if (!b.done) return <span className="muted" style={{ fontSize: 13 }}><span className="dot pulse" style={{ display: "inline-block", marginRight: 6 }} />Being reviewed…</span>;
  const m = mean(b.scores);
  return <span style={{ fontSize: 13 }}><b>{VERDICT[b.verdict as Verdict] ?? b.verdict}</b>{m && <span className="mono muted"> · {m}/10 average</span>}
    {b.summary && <span className="muted"> · {b.summary}</span>}</span>;
}

/** The Approved version (the file now: what you approved) next to the Latest (the newest version waiting for you,
 * e.g. what Dolly's new code brings, with its review). Approving the Latest makes it the Approved version. */
export default function LatestVersions({ slug, target, onOpenReview }: { slug: string; target: string; onOpenReview: (id: number) => void }) {
  const qc = useQueryClient();
  const budget = useBudget(slug).data;
  const key = ["latest", slug, target];
  const q = useQuery({ queryKey: key, queryFn: () => api<LatestData>(`/projects/${slug}/latest/?target=${encodeURIComponent(target)}`),
    refetchInterval: (x) => (x.state.data?.latest && !x.state.data.latest.review?.done ? 8000 : false) });
  const done = () => { qc.invalidateQueries({ queryKey: key }); qc.invalidateQueries({ queryKey: ["reviews", slug, target] }); };
  const approve = useMutation({ mutationFn: (item: number) => api<LatestData>(`/projects/${slug}/latest/approve/`, { json: { target, item } }),
    onSuccess: (d) => { qc.setQueryData(key, d); done(); } });
  const reject = useMutation({ mutationFn: (item: number) => api(`/changeset-items/${item}/reject/`, { json: {} }), onSuccess: done });
  const refresh = useMutation({ mutationFn: () => api<{ results: RefreshRow[] }>(`/projects/${slug}/latest/refresh/`, { json: {} }), onSuccess: done });
  const d = q.data;
  if (!d) return null;
  const a = d.approved, l = d.latest;
  const mine = refresh.data?.results.filter((r) => r.target === target) ?? [];
  const err = (approve.error ?? reject.error ?? refresh.error) as Error | null;
  return (
    <section className="panel" style={{ padding: 16, marginBottom: 20 }}>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 20 }}>
        <div>
          <span className="label">APPROVED{a?.revision ? ` · REVISION ${a.revision}` : ""}{a?.since ? ` · SINCE ${day(a.since).toUpperCase()}` : ""}</span>
          {!a ? <p className="muted">No file yet.</p> : <>
            <p style={{ margin: "0 0 6px" }}>{a.look_approved ? <><span className="dot ink" style={{ display: "inline-block", marginRight: 6 }} />Look approved</>
              : <span className="muted">In use; its look isn't approved yet</span>}</p>
            <Verdictline b={a.review} />
            {a.review && <div><button className="btn btn-text" onClick={() => onOpenReview(a.review!.id)}>Open its review</button></div>}
          </>}
        </div>
        <div>
          <span className="label">{l?.picked === "best" ? "BEST WAITING" : "LATEST"}{l ? ` · ITEM ${l.item} · ${day(l.created).toUpperCase()}` : ""}{d.pending > 1 ? ` · ${d.pending} WAITING` : ""}</span>
          {!l ? <>
            <p className="muted" style={{ margin: "0 0 8px" }}>Nothing newer than the approved version.</p>
            <button className="btn" disabled={refresh.isPending} onClick={() => okToSpend(budget, "new versions from Dolly's latest code (keyed on the CPU, then reviewed on a GPU)") && refresh.mutate()}>
              {refresh.isPending ? "Checking…" : "Check for a new version"}</button>
            {mine.length > 0 && <p className="muted" style={{ fontSize: 13 }}>{mine.some((r) => r.started) ? "A new version is being made; it appears here with its review."
              : `Nothing new to propose (${mine.map((r) => r.reason).join(", ")}).`}</p>}
          </> : <>
            <div style={{ display: "flex", gap: 12 }}>
              {l.preview_after && <img src={blobUrl(slug, l.preview_after)} alt="" style={{ width: 72, height: 90, objectFit: "cover", borderRadius: 4 }} />}
              <div>
                <p style={{ margin: "0 0 6px", whiteSpace: "pre-line" }}>{l.summary.split("\n")[0]}</p>
                <Verdictline b={l.review} />
                {l.stale && <p className="error" style={{ fontSize: 13, margin: "6px 0 0" }}>The approved file changed since this version was made, so it can't be applied as is.</p>}
              </div>
            </div>
            <div style={{ display: "flex", gap: 8, marginTop: 10, flexWrap: "wrap" }}>
              <button className="btn btn-primary" disabled={approve.isPending || l.stale} onClick={() => approve.mutate(l.item)}
                title={l.review?.done ? "Use this version, and approve its look" : "Use this version (its review isn't finished, so its look isn't approved yet)"}>
                Approve item {l.item}</button>
              <button className="btn" disabled={reject.isPending} onClick={() => reject.mutate(l.item)}>Reject</button>
              {l.review && <button className="btn btn-text" onClick={() => onOpenReview(l.review!.id)}>Open its review</button>}
            </div>
          </>}
        </div>
      </div>
      {err && <p className="error" style={{ margin: "10px 0 0" }}>{err.message}</p>}
    </section>
  );
}
