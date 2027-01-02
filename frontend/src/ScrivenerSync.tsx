import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ensurePaired, helper, HelperMissing } from "./helperClient";

type Status = { opened: boolean; folder: string; name?: string; edited?: boolean; changed?: string[]; added?: string[]; removed?: string[];
  dolly_newer?: boolean; open_in_scrivener?: boolean };
type SyncResult = { revision: number; unchanged?: boolean; conflict?: boolean; detail?: string; import_error?: string;
  import?: { summary: { added: number; changed: number; removed: number; unchanged: number } } };

/** The script's .scriv on this Mac: open it in Scrivener, see when you've saved changes there, sync them to Dolly.
 *  Dolly (S3) keeps every version. With a linked script (``script``: its Scrivener ID, set on the project's settings
 *  page) the Mac copy is that script in writing/, wherever it is there; otherwise Dolly's copy in ~/Dolly/<project>/. */
export default function ScrivenerSync({ slug, path, script, name }: { slug: string; path: string; script?: string; name?: string }) {
  const qc = useQueryClient();
  const [msg, setMsg] = useState("");
  const st = useQuery({
    queryKey: ["scriv", slug, path, script],
    queryFn: async () => { await ensurePaired(); return helper<Status>(`/scriv/status?project=${encodeURIComponent(slug)}&path=${encodeURIComponent(path)}${script ? `&script=${script}` : ""}`); },
    refetchInterval: 4000, refetchIntervalInBackground: false, retry: false,
  });
  const refresh = () => {
    for (const k of ["scriv", "screenplay", "project", "revisions", "check"]) qc.invalidateQueries({ queryKey: [k, slug] });
  };
  const open = useMutation({
    mutationFn: (launch: boolean) => helper<{ your_copy: boolean; kept: string | null; downloaded: number }>("/scriv/open",
      { project: slug, path, script, no_launch: !launch }),
    onSuccess: (r) => { setMsg(r.kept ? `Your unsynced edits were kept as ${r.kept.split("/").pop()} ${script ? `in ~/Dolly/${slug}/set-aside/` : "next to it"}.` : ""); refresh(); },
    onError: (e) => setMsg((e as Error).message),
  });
  const sync = useMutation({
    mutationFn: () => helper<SyncResult>("/scriv/sync", { project: slug, path, script }),
    onSuccess: (r) => {
      if (r.conflict) setMsg(r.detail ?? "Dolly has a newer version; update the local copy first.");
      else if (r.unchanged) setMsg("Nothing to sync.");
      else if (r.import_error) setMsg(`Saved as revision ${r.revision}, but the script couldn't be read: ${r.import_error}`);
      else {
        const s = r.import?.summary;
        setMsg(`Synced as revision ${r.revision}` + (s ? ` · ${[s.changed && `${s.changed} scene${s.changed === 1 ? "" : "s"} changed`,
          s.added && `${s.added} new`, s.removed && `${s.removed} removed`].filter(Boolean).join(" · ") || "no scene changes"}` : ""));
      }
      refresh();
    },
    onError: (e) => setMsg((e as Error).message),
  });
  if (st.isError) {
    return st.error instanceof HelperMissing
      ? <span className="muted" style={{ fontSize: 13 }} title={st.error.message}>Start the Dolly helper to edit in Scrivener</span>
      : <span className="muted" style={{ fontSize: 13 }}>{(st.error as Error).message}</span>;
  }
  const s = st.data;
  const n = s ? (s.changed?.length ?? 0) + (s.added?.length ?? 0) + (s.removed?.length ?? 0) : 0;
  const busy = open.isPending || sync.isPending;
  let line = "", action: JSX.Element | null = null;
  if (!s) line = "";
  else if (!s.opened) {
    line = script ? `Linked to ${s.name ?? name}` : "";
    action = <button className="btn btn-secondary" disabled={busy} onClick={() => open.mutate(true)}>{open.isPending ? "Opening…" : "Open in Scrivener"}</button>;
  } else if (s.edited && s.dolly_newer) {
    line = "You changed the script in Scrivener, and Dolly has a newer version too (for example approved fixes).";
    action = <button className="btn btn-secondary" disabled={busy} onClick={() => open.mutate(false)}
      title="Gets Dolly's version; your edits are kept as a copy next to it">Update local copy</button>;
  } else if (s.edited) {
    line = `Changed in Scrivener: ${n} file${n === 1 ? "" : "s"}${s.open_in_scrivener ? " (Scrivener is open; what it has saved is synced)" : ""}.`;
    action = <button className="btn btn-primary" disabled={busy} onClick={() => sync.mutate()}>{sync.isPending ? "Syncing…" : "Sync to Dolly"}</button>;
  } else if (s.dolly_newer) {
    line = "Dolly has a newer version than your Scrivener copy.";
    action = <button className="btn btn-secondary" disabled={busy} onClick={() => open.mutate(false)}>{open.isPending ? "Updating…" : "Update local copy"}</button>;
  } else {
    line = script ? `${s.name ?? name} is in sync.` : "Scrivener copy is in sync.";
    action = <button className="btn btn-secondary" disabled={busy} onClick={() => open.mutate(true)}>Open in Scrivener</button>;
  }
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap", justifyContent: "flex-end" }}>
      {(msg || line) && <span className="muted" style={{ fontSize: 13, maxWidth: 420, textAlign: "right" }}>{msg || line}</span>}
      {action}
    </div>
  );
}
