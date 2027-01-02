import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useLocation } from "react-router-dom";
import { api } from "./api";
import { LIP_SYNC_TODO, lipSyncAllText, lipSyncLine, recorded, recordingSheet, toLipSync, lipVoiceLine, lipSyncAgainText, type LipSync } from "./recording";
import { okToSpend, useBudget } from "./budget";
import { StartProposal, TakeFit, type PerfItem } from "./scene/Performance";

/** How a take sits in its shot's frames (timing.py): only too_long, before_cut, past_cut and near_cut carry a message. */
type Fit = { state: "fits" | "too_long" | "before_cut" | "past_cut" | "near_cut" | "untimed" | "no_sheet"; message: string | null };
type Take = { item: string; name: string; transcribed: boolean; heard: number; start: number | null; fit?: Fit };
const FIT_TAG: Record<string, string> = { too_long: "longer than the shot", before_cut: "starts before the shot",
  past_cut: "runs past the cut", near_cut: "close to a cut" };
type Line = {
  scene: string; scene_number: number; heading: string; element: number; cue: string; extension: string; parenthetical: string; text: string;
  shot: { slug: string; title: string; has_file: boolean; seconds?: number | null; timed?: boolean } | null; takes: Take[];
  before?: { cue: string; text: string } | null;                 // the line it answers (someone else's, just before)
};
type DialogueData = {
  character: { slug: string; name: string }; voice: { kind: string } | null; voice_status: { ready: boolean; missing: string[] };
  imported: boolean; lines: Line[];
  timing?: { shot: string; item: string; name: string; state: Fit["state"]; message: string }[];   // takes that don't fit their shot
  takes?: TakeTiming[];
  counts?: { lines: number; scenes: number; in_shots: number; with_file: number; recorded: number };
  /** What one lip sync has cost lately (the median of the last ten), for "Lip sync N takes"; null before the first. */
  lip_sync_each_usd?: number | null;
};
/** Each recorded take once, against its shot's cuts, with the start frame Dolly proposes when it doesn't fit and, once
 *  moved, where its applied lip sync still sits (backend production.dialogue). */
type TakeTiming = { shot: string; item: string; name: string; start_frame: number; scene_number: number;
  fit: NonNullable<PerfItem["fit"]>; start_proposal: PerfItem["start_proposal"]; reapply: PerfItem["reapply"];
  transcribed?: boolean; lip_sync?: LipSync };
const KIND: Record<string, string> = { synthetic: "synthetic", recorded: "recorded", converted: "recorded and converted" };

/** Every line the script gives the character, in script order: the shot it falls in, the voice it would use, and any
 *  take already recorded for it. Nothing is generated here; it shows what's ready and what's missing. */
export default function Dialogue({ slug, item }: { slug: string; item: string }) {
  const q = useQuery({ queryKey: ["dialogue", slug, item], queryFn: () => api<DialogueData>(`/projects/${slug}/characters/${item}/dialogue/`) });
  const [missingOnly, setMissingOnly] = useState(false);
  const d = q.data;
  const ref = useRef<HTMLDivElement>(null);
  const { hash } = useLocation();
  useEffect(() => {                                  // the Characters list links here (…/<character>#dialogue)
    if (d && hash === "#dialogue") ref.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [d, hash]);
  if (!d) return null;
  const c = d.counts;
  const lines = missingOnly ? d.lines.filter((l) => !recorded(l)) : d.lines;
  const scenes: { number: number; heading: string; lines: Line[] }[] = [];
  for (const l of lines) {
    const last = scenes[scenes.length - 1];
    if (last && last.number === l.scene_number) last.lines.push(l);
    else scenes.push({ number: l.scene_number, heading: l.heading, lines: [l] });
  }
  return (
    <div className="panel" id="dialogue" ref={ref} style={{ padding: 24, marginTop: 24, scrollMarginTop: 24 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 12, flexWrap: "wrap" }}>
        <h3 style={{ margin: 0 }}>Dialogue</h3>
        <span className="mono">{d.voice ? `${KIND[d.voice.kind] ?? d.voice.kind} voice · ${d.voice_status.ready ? "ready" : `needs ${d.voice_status.missing.join(", ")}`}` : "no voice yet"}</span>
      </div>
      {!d.imported ? <p className="muted" style={{ fontSize: 14 }}>Import the script to see this character's lines.</p>
        : !d.lines.length ? <p className="muted" style={{ fontSize: 14 }}>The script gives {d.character.name} no lines (cues are matched by name and aliases).</p>
        : <>
          {c && <p className="muted" style={{ fontSize: 14, margin: "6px 0 12px" }}>
            {c.lines} line{c.lines === 1 ? "" : "s"} in {c.scenes} scene{c.scenes === 1 ? "" : "s"} · {c.in_shots} in a shot · {c.with_file} in a shot with a file · <span style={{ color: "var(--ink)" }}>{c.recorded} recorded</span></p>}
          {d.takes && d.takes.length > 0 && <Takes slug={slug} item={item} takes={d.takes} each={d.lip_sync_each_usd} />}
          <div style={{ display: "flex", gap: 16, alignItems: "center", flexWrap: "wrap", marginBottom: 8 }}>
            <label style={{ fontSize: 13, display: "inline-flex", gap: 6, alignItems: "center" }}>
              <input type="checkbox" checked={missingOnly} onChange={(e) => setMissingOnly(e.target.checked)} />Only lines without a recorded take</label>
            <span style={{ flex: 1 }} />
            <button className="btn btn-text" disabled={d.lines.every(recorded)}
              title={d.lines.every(recorded) ? "Every line has a recorded take" : "The lines without a recorded take, by scene and shot, each with the line it answers: plain text to print or send"}
              onClick={() => download(`${d.character.slug}-recording-sheet.txt`, recordingSheet(d.character.name, d.lines))}>Recording sheet</button>
          </div>
          {scenes.map((s) => (
            <div key={s.number} className="dialogue-scene">
              <span className="label">SCENE {s.number} · {s.heading || "untitled"}</span>
              {s.lines.map((l) => (
                <div key={l.element} className="dialogue-line">
                  <div>
                    {l.parenthetical && <span className="muted" style={{ fontSize: 13 }}>{l.parenthetical} </span>}
                    <span style={{ color: "var(--ink)" }}>{l.text}</span>
                    {l.extension && <span className="mono" style={{ fontSize: 11 }}> · {l.extension}</span>}
                  </div>
                  <div className="dialogue-meta">
                    {l.shot ? <Link className="mono" to={`../../scenes/${l.shot.slug}`} relative="path">{l.shot.slug}{l.shot.has_file ? "" : " · no file yet"}</Link>
                      : <span className="mono">no shot yet</span>}
                    {l.takes.filter((t) => t.heard > 0).map((t) => <span key={t.item} className="issue-tag still" title={t.start != null ? `at ${t.start.toFixed(1)} s in the take` : undefined}>take · {t.name} · heard {Math.round(t.heard * 100)}%</span>)}
                    {l.takes.filter((t) => t.heard > 0 && t.fit?.message).map((t) => (
                      <span key={`fit-${t.item}`} className="issue-tag" title={t.fit!.message!}>{FIT_TAG[t.fit!.state] ?? "timing"}</span>))}
                    {!recorded(l) && l.takes.length > 0 && <span className="issue-tag" title={l.takes.map((t) => t.name).join(", ")}>
                      {l.takes.some((t) => !t.transcribed) ? "a take, not timed yet" : "not heard in the takes"}</span>}
                    {!recorded(l) && !l.takes.length && <span className="muted" style={{ fontSize: 12 }}>no take yet</span>}
                  </div>
                </div>
              ))}
            </div>
          ))}
        </>}
    </div>
  );
}

/** The character's recorded takes against their shots: the speech as a bar between the shot's two cuts (as in the
 *  Performance panel), what doesn't fit named, and the start frame Dolly proposes with Approve (the Performance panel's
 *  endpoint: a revision of the shot's performance; refused when the proposal changed). Where a line sits is yours. */
function Takes({ slug, item, takes, each }: { slug: string; item: string; takes: TakeTiming[]; each?: number | null }) {
  const qc = useQueryClient();
  const budget = useBudget(slug).data;
  const off = takes.filter((t) => t.fit.message && t.fit.state !== "near_cut").length;
  const unsynced = takes.filter((t) => t.lip_sync && LIP_SYNC_TODO.includes(t.lip_sync.state)).length;
  const todo = toLipSync(takes);
  // one lip sync per take that has none, each a change to its shot to approve (the Performance panel's Lip sync)
  const all = useMutation({
    mutationFn: () => api<{ started: { shot: string; item: string; job: string }[]; skipped: { shot: string; item: string; why: string }[] }>(
      `/projects/${slug}/characters/${item}/dialogue/lipsync/`, { json: { takes: todo.map((t) => ({ shot: t.shot, item: t.item })) } }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["dialogue", slug, item] }); qc.invalidateQueries({ queryKey: ["jobs", slug] }); },
  });
  const start = () => window.confirm(lipSyncAllText(todo.length, each)) && okToSpend(budget, `${todo.length} lip sync${todo.length === 1 ? "" : "s"}`) && all.mutate();
  // a take whose lip sync doesn't follow its voice, lip synced again (the new one follows the audio); a change to approve
  const again = useMutation({
    mutationFn: (t: TakeTiming) => api<{ started: { shot: string; item: string; job: string }[]; skipped: { shot: string; item: string; why: string }[] }>(
      `/projects/${slug}/characters/${item}/dialogue/lipsync/`, { json: { takes: [{ shot: t.shot, item: t.item }], again: true } }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["dialogue", slug, item] }); qc.invalidateQueries({ queryKey: ["jobs", slug] }); },
  });
  const redo = (t: TakeTiming) => window.confirm(lipSyncAgainText(t.name, t.shot, each)) && okToSpend(budget, "a lip sync") && again.mutate(t);
  return (
    <div className="dialogue-takes">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 12, flexWrap: "wrap" }}>
        <span className="label">TAKES IN THEIR SHOTS · {takes.length}{off ? ` · ${off} don't fit` : ""}{unsynced ? ` · ${unsynced} not lip synced` : ""}</span>
        {todo.length > 0 && <button className="btn btn-secondary" style={{ padding: "4px 12px" }} disabled={all.isPending} onClick={start}
          title="Each take is lip synced at its start frame and comes back as a change to its shot for you to approve">
          Lip sync {todo.length} take{todo.length === 1 ? "" : "s"}</button>}
      </div>
      {all.data && <p className="muted" style={{ fontSize: 13, margin: "4px 0 8px" }}>
        {all.data.started.length ? `Started ${all.data.started.length} lip sync${all.data.started.length === 1 ? "" : "s"}: each lands as a change to its shot for you to approve.` : "Nothing started."}
        {all.data.skipped.length > 0 && ` Skipped ${all.data.skipped.map((x) => `${takes.find((t) => t.shot === x.shot && t.item === x.item)?.name ?? x.item} in ${x.shot} (${x.why})`).join(", ")}.`}</p>}
      {(all.error as Error | null) && <p className="error" style={{ fontSize: 13 }}>{(all.error as Error).message}</p>}
      {again.data && <p className="muted" style={{ fontSize: 13, margin: "4px 0 8px" }}>
        {again.data.started.length ? "Lip syncing it again: the new one lands as a change to its shot for you to approve."
          : `Not started: ${again.data.skipped.map((x) => x.why).join(", ")}.`}</p>}
      {(again.error as Error | null) && <p className="error" style={{ fontSize: 13 }}>{(again.error as Error).message}</p>}
      {takes.map((t) => (
        <div key={`${t.shot}/${t.item}`} className="dialogue-take">
          <div style={{ display: "flex", justifyContent: "space-between", gap: 8, alignItems: "baseline", flexWrap: "wrap" }}>
            <span><Link className="mono" to={`../../scenes/${t.shot}`} relative="path">{t.shot}</Link>
              <span style={{ color: "var(--ink)", marginLeft: 8 }}>{t.name}</span></span>
            <span className="mono" style={{ fontSize: 12 }}>scene {t.scene_number} · frame {t.start_frame}</span>
          </div>
          {t.fit.speech && t.fit.shot_seconds != null ? <TakeFit fit={t.fit} />
            : <span className="muted" style={{ fontSize: 12 }}>{t.fit.state === "no_sheet" ? `${t.shot} isn't timed yet (no Scene sheet)` : "Not transcribed yet"}</span>}
          {t.lip_sync && (() => {
            const l = lipSyncLine(t.lip_sync, t.transcribed ?? true);
            return <p className={`dialogue-lipsync${l.todo ? " todo" : ""}`}>
              <span className={`dot${l.todo ? "" : t.lip_sync.state === "approved" ? " ink" : " pencil"}`} aria-hidden />{l.text}
              {l.todo && (t.transcribed ?? true) && <>{" · "}<Link to={`../../scenes/${t.shot}`} relative="path">Lip sync it in {t.shot}</Link></>}
              {t.lip_sync.state === "pending" && <>{" · "}<Link to={`../../scenes/${t.shot}`} relative="path">Decide in {t.shot}</Link></>}</p>;
          })()}
          {(() => {
            const v = lipVoiceLine(t.lip_sync?.voice);
            return v && <p className={`dialogue-lipsync${v.off ? " todo" : ""}`} title="The keyed jaw against the take's loudness: report only">
              <span className={`dot${v.off ? "" : " hollow"}`} aria-hidden />{v.text}
              {v.off && <>{" · "}<button className="btn btn-text" style={{ padding: 0, fontSize: "inherit" }} disabled={again.isPending}
                onClick={() => redo(t)} title="Lip sync it again at its start frame: the new one follows the take's audio, as a change to approve">
                Lip sync again</button></>}</p>;
          })()}
          {t.start_proposal && <StartProposal slug={slug} shot={t.shot} i={{ id: t.item }} p={t.start_proposal} refresh={[["dialogue", slug, item]]} />}
          {t.reapply && <p className="muted" style={{ fontSize: 12, margin: "6px 0 0" }}>
            Now starts at frame {t.reapply.start_frame}; its lip sync is still at frame {t.reapply.applied} in the shot.{" "}
            <Link to={`../../scenes/${t.shot}`} relative="path">Lip sync it again in {t.shot}</Link> to move it.</p>}
        </div>
      ))}
    </div>
  );
}

export function download(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
