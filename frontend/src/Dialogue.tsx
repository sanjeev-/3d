import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "./api";

/** How a take sits in its shot's frames (timing.py): only too_long, before_cut, past_cut and near_cut carry a message. */
type Fit = { state: "fits" | "too_long" | "before_cut" | "past_cut" | "near_cut" | "untimed" | "no_sheet"; message: string | null };
type Take = { item: string; name: string; transcribed: boolean; heard: number; start: number | null; fit?: Fit };
const FIT_TAG: Record<string, string> = { too_long: "longer than the shot", before_cut: "starts before the shot",
  past_cut: "runs past the cut", near_cut: "close to a cut" };
type Line = {
  scene: string; scene_number: number; heading: string; element: number; cue: string; extension: string; parenthetical: string; text: string;
  shot: { slug: string; title: string; has_file: boolean } | null; takes: Take[];
};
type DialogueData = {
  character: { slug: string; name: string }; voice: { kind: string } | null; voice_status: { ready: boolean; missing: string[] };
  imported: boolean; lines: Line[];
  timing?: { shot: string; item: string; name: string; state: Fit["state"]; message: string }[];   // takes that don't fit their shot
  counts?: { lines: number; scenes: number; in_shots: number; with_file: number; recorded: number };
};
const KIND: Record<string, string> = { synthetic: "synthetic", recorded: "recorded", converted: "recorded and converted" };

/** Every line the script gives the character, in script order: the shot it falls in, the voice it would use, and any
 *  take already recorded for it. Nothing is generated here; it shows what's ready and what's missing. */
export default function Dialogue({ slug, item }: { slug: string; item: string }) {
  const q = useQuery({ queryKey: ["dialogue", slug, item], queryFn: () => api<DialogueData>(`/projects/${slug}/characters/${item}/dialogue/`) });
  const [missingOnly, setMissingOnly] = useState(false);
  const d = q.data;
  if (!d) return null;
  const c = d.counts;
  const recorded = (l: Line) => l.takes.some((t) => t.heard > 0);
  const lines = missingOnly ? d.lines.filter((l) => !recorded(l)) : d.lines;
  const scenes: { number: number; heading: string; lines: Line[] }[] = [];
  for (const l of lines) {
    const last = scenes[scenes.length - 1];
    if (last && last.number === l.scene_number) last.lines.push(l);
    else scenes.push({ number: l.scene_number, heading: l.heading, lines: [l] });
  }
  return (
    <div className="panel" style={{ padding: 24, marginTop: 24 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 12, flexWrap: "wrap" }}>
        <h3 style={{ margin: 0 }}>Dialogue</h3>
        <span className="mono">{d.voice ? `${KIND[d.voice.kind] ?? d.voice.kind} voice · ${d.voice_status.ready ? "ready" : `needs ${d.voice_status.missing.join(", ")}`}` : "no voice yet"}</span>
      </div>
      {!d.imported ? <p className="muted" style={{ fontSize: 14 }}>Import the script to see this character's lines.</p>
        : !d.lines.length ? <p className="muted" style={{ fontSize: 14 }}>The script gives {d.character.name} no lines (cues are matched by name and aliases).</p>
        : <>
          {c && <p className="muted" style={{ fontSize: 14, margin: "6px 0 12px" }}>
            {c.lines} line{c.lines === 1 ? "" : "s"} in {c.scenes} scene{c.scenes === 1 ? "" : "s"} · {c.in_shots} in a shot · {c.with_file} in a shot with a file · <span style={{ color: "var(--ink)" }}>{c.recorded} recorded</span></p>}
          {d.timing && d.timing.length > 0 && (
            <ul className="continuity" aria-label="Takes that don't fit their shot" style={{ marginBottom: 12 }}>
              {d.timing.map((t) => (
                <li key={`${t.shot}/${t.item}`} className={t.state === "near_cut" ? "note" : "warning"}>
                  {t.state !== "near_cut" && <span className="dot" aria-label="warning" />}
                  <span className="label" style={{ margin: 0 }}>TIMING</span>
                  <span>{t.message} <span className="mono" style={{ fontSize: 11 }}>{t.name}</span></span></li>
              ))}
            </ul>)}
          <label style={{ fontSize: 13, display: "inline-flex", gap: 6, alignItems: "center", marginBottom: 8 }}>
            <input type="checkbox" checked={missingOnly} onChange={(e) => setMissingOnly(e.target.checked)} />Only lines without a recorded take</label>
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
