import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, blobUrl, type Changeset } from "./api";
import { ago } from "./time";

const STATE: Record<string, string> = { pending: "Waiting for you", approved: "Approved", rejected: "Rejected", conflict: "Conflict" };

/** Before/after review of what an agent proposed. Nothing reaches the project until an item is approved. */
export default function Review({ slug, target, job, compact = false }: { slug: string; target?: string; job?: string; compact?: boolean }) {
  const qc = useQueryClient();
  const q = new URLSearchParams();
  if (target) q.set("target", target);
  if (job) q.set("job", job);
  const sets = useQuery({ queryKey: ["changesets", slug, target ?? "", job ?? ""],
    queryFn: () => api<Changeset[]>(`/projects/${slug}/changesets/?${q}`), refetchInterval: 15_000 });
  const decide = useMutation({
    mutationFn: ({ id, d }: { id: number; d: "approve" | "reject" }) => api<Changeset>(`/changeset-items/${id}/${d}/`, { method: "POST" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["changesets", slug] });
      qc.invalidateQueries({ queryKey: ["prod", slug] });
      qc.invalidateQueries({ queryKey: ["jobs", slug] });
      qc.invalidateQueries({ queryKey: ["project", slug] });
    },
  });
  const list = (sets.data ?? []).filter((c) => !compact || c.status === "open" || c.items.some((i) => i.state !== "pending"));
  if (!list.length) return null;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      {list.slice(0, compact ? 3 : 10).map((cs) => cs.items.map((it) => (
        <section key={it.id} className="panel" style={{ padding: 20 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 16 }}>
            <span className="label" style={{ margin: 0 }}>PROPOSED CHANGE · {it.path}</span>
            <span className="mono">{ago(cs.created)}</span>
          </div>
          <p style={{ color: "var(--ink)", whiteSpace: "pre-wrap", margin: "10px 0 14px" }}>{it.summary || cs.summary}</p>
          {(it.preview_before || it.preview_after) && (
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12, marginBottom: 14 }}>
              {[["Before", it.preview_before], ["After", it.preview_after]].map(([label, h]) => (
                <figure key={label} style={{ margin: 0 }}>
                  <span className="label">{label!.toUpperCase()}</span>
                  {h ? <img src={blobUrl(slug, h)} alt={`${label} preview`} style={{ width: "100%", borderRadius: 12, border: "var(--hairline)", display: "block" }} />
                     : <div className="muted">no preview</div>}
                </figure>
              ))}
            </div>
          )}
          {it.steps.length > 0 && (
            <details style={{ marginBottom: 14 }}><summary className="muted" style={{ cursor: "pointer", fontSize: 14 }}>{it.steps.length} step{it.steps.length === 1 ? "" : "s"}</summary>
              <ol style={{ margin: "8px 0 0", paddingLeft: 20, fontSize: 14 }}>{it.steps.map((s, i) => <li key={i}>{s}</li>)}</ol></details>
          )}
          {it.state === "pending" ? (
            <div style={{ display: "flex", gap: 10 }}>
              <button className="btn btn-primary" disabled={decide.isPending} onClick={() => decide.mutate({ id: it.id, d: "approve" })}>Approve</button>
              <button className="btn btn-secondary" disabled={decide.isPending} onClick={() => decide.mutate({ id: it.id, d: "reject" })}>Reject</button>
            </div>
          ) : (
            <span className="chip"><span className={`dot ${it.state === "approved" ? "ink" : it.state === "conflict" ? "" : "pencil"}`} />
              {STATE[it.state]}{it.applied_revision ? ` · revision ${it.applied_revision}` : ""}{it.decided_by ? ` · ${it.decided_by}` : ""}</span>
          )}
          {it.state === "conflict" && <p className="muted" style={{ fontSize: 14, marginBottom: 0 }}>The file changed in the project after this job started, so applying it would overwrite newer work. Run the update again.</p>}
        </section>
      )))}
    </div>
  );
}
