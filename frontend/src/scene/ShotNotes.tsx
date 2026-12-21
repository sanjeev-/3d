import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";

type Note = { id: number; text: string; author: string | null; created: string; resolved: boolean; resolved_by: string | null; resolved_at: string | null };
type Approval = { id: number; by: string | null; at: string; revision: number | null; blend_hash: string; current: boolean };
type NotesData = { shot: string; has_file: boolean; notes: Note[]; open: number; approval: Approval | null; cleared: Approval | null };

const when = (t: string) => new Date(t).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

/** A shot's notes (open until resolved) and its approval: who approved which version of the shot file. Any change to
 *  the shot file clears the approval, so an approved shot is always the version that was looked at. */
export default function ShotNotes({ slug, shot }: { slug: string; shot: string }) {
  const qc = useQueryClient();
  const key = ["shot-notes", slug, shot];
  const q = useQuery({ queryKey: key, queryFn: () => api<NotesData>(`/projects/${slug}/shots/${shot}/notes/`) });
  const done = (d: NotesData) => { qc.setQueryData(key, d); qc.invalidateQueries({ queryKey: ["board", slug] }); };
  const [text, setText] = useState("");
  const [showResolved, setShowResolved] = useState(false);
  const add = useMutation({ mutationFn: () => api<NotesData>(`/projects/${slug}/shots/${shot}/notes/`, { json: { text } }),
    onSuccess: (d) => { done(d); setText(""); } });
  const resolve = useMutation({ mutationFn: ({ id, resolved }: { id: number; resolved: boolean }) =>
    api<NotesData>(`/projects/${slug}/shots/${shot}/notes/${id}/resolve/`, { json: { resolved } }), onSuccess: done });
  const approve = useMutation({ mutationFn: (on: boolean) => api<NotesData>(`/projects/${slug}/shots/${shot}/approve/`, on ? { method: "POST" } : { method: "DELETE" }),
    onSuccess: done });
  const d = q.data;
  if (!d) return null;
  const open = d.notes.filter((n) => !n.resolved), resolved = d.notes.filter((n) => n.resolved);
  const err = (add.error || resolve.error || approve.error) as Error | null;
  return (
    <section className="panel shot-notes">
      <div className="shot-notes-head">
        <span className="label" style={{ margin: 0 }}>NOTES · {d.open} OPEN</span>
        <span style={{ flex: 1 }} />
        {d.approval ? <>
          <span className="chip"><span className="dot ink" />Approved by {d.approval.by ?? "someone"} · {when(d.approval.at)}{d.approval.revision ? ` · revision ${d.approval.revision}` : ""}</span>
          <button className="btn btn-text" disabled={approve.isPending} onClick={() => approve.mutate(false)}>Withdraw</button>
        </> : <>
          {d.cleared && <span className="muted" style={{ fontSize: 13 }}>Approved by {d.cleared.by ?? "someone"} {when(d.cleared.at)}; the shot has changed since.</span>}
          <button className="btn" disabled={!d.has_file || approve.isPending} title={d.open ? `${d.open} note${d.open === 1 ? " is" : "s are"} still open` : undefined}
            onClick={() => (!d.open || window.confirm(`${d.open} note${d.open === 1 ? " is" : "s are"} still open. Approve this version of the shot anyway?`)) && approve.mutate(true)}>
            Approve this shot</button>
        </>}
      </div>
      {open.map((n) => <NoteRow key={n.id} n={n} onToggle={() => resolve.mutate({ id: n.id, resolved: true })} busy={resolve.isPending} />)}
      {resolved.length > 0 && <button className="btn btn-text" style={{ padding: 0, minHeight: 0, fontSize: 13 }} onClick={() => setShowResolved(!showResolved)}>
        {showResolved ? "Hide" : "Show"} {resolved.length} resolved</button>}
      {showResolved && resolved.map((n) => <NoteRow key={n.id} n={n} onToggle={() => resolve.mutate({ id: n.id, resolved: false })} busy={resolve.isPending} />)}
      <form className="shot-notes-add" onSubmit={(e) => { e.preventDefault(); if (text.trim()) add.mutate(); }}>
        <input className="input" value={text} onChange={(e) => setText(e.target.value)} placeholder="Add a note on this shot, e.g. “eyeline drifts at frame 40”" aria-label="New note" />
        <button className="btn" type="submit" disabled={!text.trim() || add.isPending}>Add note</button>
      </form>
      {err && <p className="error" style={{ margin: "6px 0 0" }}>{err.message}</p>}
    </section>
  );
}

function NoteRow({ n, onToggle, busy }: { n: Note; onToggle: () => void; busy: boolean }) {
  return (
    <div className={`shot-note${n.resolved ? " resolved" : ""}`}>
      <span style={{ color: n.resolved ? "var(--lead)" : "var(--ink)" }}>{n.text}</span>
      <span className="mono">{n.author ?? "—"} · {when(n.created)}{n.resolved ? ` · resolved by ${n.resolved_by ?? "—"}` : ""}</span>
      <button className="btn btn-text" disabled={busy} onClick={onToggle}>{n.resolved ? "Reopen" : "Resolve"}</button>
    </div>
  );
}
