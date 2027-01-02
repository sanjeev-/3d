/** A recording sheet for a character's lines (VISION.md: voices and dialogue, "recording … lines from the script"):
 *  the script's own words in script order, grouped by scene and shot, each with its parenthetical and the line it
 *  answers, and how long its shot is, for a recording session. Nothing is written or chosen here. */

export type SheetLine = {
  scene_number: number; heading: string; element: number; cue: string; extension: string; parenthetical: string; text: string;
  before?: { cue: string; text: string } | null;
  shot: { slug: string; seconds?: number | null; timed?: boolean } | null;
  takes: { heard: number }[];
  /** Who speaks it, on a scene's sheet (several characters); a character's own sheet uses its name. */
  character?: { name: string };
};

export const recorded = (l: Pick<SheetLine, "takes">) => l.takes.some((t) => t.heard > 0);

/** Plain text, ready to print or send: ``all`` includes lines that already have a recorded take. ``name``: the
 *  character, or for a scene's sheet its title (each line then names its own speaker, ``character``). */
export function recordingSheet(name: string, lines: SheetLine[], { all = false, project = "" } = {}): string {
  const todo = all ? lines : lines.filter((l) => !recorded(l));
  const head = [`${name} · recording sheet${project ? ` · ${project}` : ""}`,
    all ? `${lines.length} line${lines.length === 1 ? "" : "s"}, ${lines.filter(recorded).length} already recorded`
        : `${todo.length} line${todo.length === 1 ? "" : "s"} without a recorded take (of ${lines.length})`];
  const out = [...head, ""];
  let scene = -1, shot: string | null | undefined = undefined;
  let last = "";                                     // the line just printed: a line answering it doesn't repeat it
  for (const l of todo) {
    if (l.scene_number !== scene) {
      scene = l.scene_number; shot = undefined;
      out.push("", `SCENE ${l.scene_number} · ${l.heading || "untitled"}`);
    }
    const s = l.shot?.slug ?? null;
    if (s !== shot) {
      shot = s;
      const len = l.shot?.seconds ? ` · ${l.shot.timed ? "" : "about "}${l.shot.seconds.toFixed(1)} s` : "";
      out.push("", s ? `  ${s}${len}` : "  (not in a shot yet)");
    }
    out.push("");
    if (l.before && l.before.text !== last) out.push(`      ${l.before.cue}: ${l.before.text}`);
    last = l.text;
    out.push(`    ${(l.character?.name ?? name).toUpperCase()}${l.extension ? ` (${l.extension})` : ""}${l.parenthetical ? ` ${l.parenthetical}` : ""}${recorded(l) && all ? "  [recorded]" : ""}`);
    out.push(`    ${l.text}`);
  }
  if (!todo.length) out.push("Every line has a recorded take.");
  return out.join("\n").replace(/\n{3,}/g, "\n\n") + "\n";
}

const VOICE_KIND: Record<string, string> = { synthetic: "synthetic", recorded: "recorded", converted: "recorded and converted" };

/** "Synthetic voice · ready", "Recorded voice · needs a recording", "No voice yet": a character's voice in a line. */
export function voiceLine(voice: { kind: string } | null | undefined, status: { ready: boolean; missing: string[] } | undefined): string {
  if (!voice) return "No voice yet";
  const kind = VOICE_KIND[voice.kind] ?? voice.kind;
  const state = status?.ready ? "ready" : status?.missing.length ? `needs ${status.missing.join(", ")}` : "";
  return `${kind.charAt(0).toUpperCase()}${kind.slice(1)} voice${state ? ` · ${state}` : ""}`;
}

/** The Characters list's counts for one character (backend ``production.dialogue.dialogue_counts``). */
export type DialogueCounts = { lines: number; recorded: number; takes: number; takes_off: number; takes_near: number;
  /** Takes with no lip sync approved or on its way (none yet, rejected, conflict). */
  no_lip_sync?: number };

/** "12 of 30 lines recorded · 2 takes don't fit · 1 close to a cut · 3 not lip synced", or "No lines in the script".
 *  ``off``: some take doesn't fit its shot. */
export function dialogueLine(c: DialogueCounts): { text: string; off: boolean } {
  if (!c.lines) return { text: "No lines in the script", off: false };
  const parts = [`${c.recorded} of ${c.lines} line${c.lines === 1 ? "" : "s"} recorded`];
  if (c.takes_off) parts.push(`${c.takes_off} take${c.takes_off === 1 ? " doesn't" : "s don't"} fit`);
  if (c.takes_near) parts.push(`${c.takes_near} close to a cut`);
  if (c.no_lip_sync) parts.push(`${c.no_lip_sync} not lip synced`);
  return { text: parts.join(" · "), off: c.takes_off > 0 };
}

/** A take's lip sync, from its last application (backend production.dialogue._lip_sync). */
export type LipSync = { state: "none" | "applying" | "pending" | "approved" | "rejected" | "conflict"; start_frame: number | null;
  /** How its mouth reads against the take's voice (dolly_core.lipcheck), when that lip sync was checked. */
  voice?: LipVoice };
export type LipVoice = { ok: boolean; from: "audio" | "words"; issues: number; first: string; skipped?: string | null };

/** "In sync with the voice" / "Mouth shut on a loud sound, frames 1030–1040 (0.46 s)" / "… and 2 more"; ``off``: the
 *  mouth doesn't follow the voice somewhere. Null when it wasn't checked or couldn't be judged. */
export function lipVoiceLine(v: LipVoice | undefined): { text: string; off: boolean } | null {
  if (!v || v.skipped) return null;
  const against = v.from === "words" ? " (against the words; no audio)" : "";
  if (v.ok) return { text: `In sync with the voice${against}`, off: false };
  const more = v.issues > 1 ? ` and ${v.issues - 1} more` : "";
  return { text: `${v.first.charAt(0).toUpperCase()}${v.first.slice(1)}${more}${against}`, off: true };
}
export const LIP_SYNC_TODO: LipSync["state"][] = ["none", "rejected", "conflict"];

/** The takes "Lip sync N takes" would start: transcribed, with no lip sync approved or on its way. */
export const toLipSync = <T extends { transcribed?: boolean; lip_sync?: LipSync }>(takes: T[]) =>
  takes.filter((t) => (t.transcribed ?? true) && t.lip_sync && LIP_SYNC_TODO.includes(t.lip_sync.state));

const dollars = (x: number) => `$${x.toFixed(2)}`;

/** What "Lip sync N takes" says before it starts them: how many, where they land, and roughly what they cost from
 *  what one has cost lately (``each``: dollars, null before the first). */
export function lipSyncAllText(n: number, each: number | null | undefined): string {
  const cost = each != null ? ` On Modal, about ${dollars(each * n)} in all (${dollars(each)} each, from recent lip syncs).`
    : " On Modal (CPU), a few cents each.";
  return `Lip sync ${n} take${n === 1 ? "" : "s"} at ${n === 1 ? "its" : "their"} start frame${n === 1 ? "" : "s"}?${cost}`
    + " Each comes back as a change to its shot for you to approve; nothing is applied until you do.";
}

/** "Lip synced at frame 1010" / "Lip sync at frame 1010, waiting for you" / "No lip sync yet" ...; ``todo``: nothing
 *  approved or on its way, so the take needs lip syncing in its shot (``transcribed``: it can be, once transcribed). */
export function lipSyncLine(l: LipSync, transcribed = true): { text: string; todo: boolean } {
  const at = l.start_frame != null ? ` at frame ${l.start_frame}` : "";
  switch (l.state) {
    case "approved": return { text: `Lip synced${at}`, todo: false };
    case "pending": return { text: `Lip sync${at}, waiting for you`, todo: false };
    case "applying": return { text: "Lip syncing…", todo: false };
    case "rejected": return { text: `Lip sync${at} rejected`, todo: true };
    case "conflict": return { text: `Lip sync${at} conflicted with a newer version of the shot`, todo: true };
    default: return { text: transcribed ? "No lip sync yet" : "No lip sync yet: it needs its transcript first", todo: true };
  }
}

/** What changed: one character's takes added in the window (backend production.dialogue.dialogue_since). */
export type DialogueSince = {
  character: { slug: string | null; name: string }; takes: number; shots: string[]; at: string;
  recorded_before: number | null; recorded: number | null; lines: number | null;
};

/** "Viktor: 3 takes in sh010, sc01_sh020" and "5 more lines recorded (12 of 30)"; ``to``: the character's Dialogue
 *  panel, or the first shot for a take whose character isn't in the project. */
export function dialogueSinceLine(d: DialogueSince): { main: string; sub: string; to: string } {
  const shots = d.shots.length > 3 ? `${d.shots.slice(0, 3).join(", ")} and ${d.shots.length - 3} more` : d.shots.join(", ");
  const main = `${d.character.name}: ${d.takes} take${d.takes === 1 ? "" : "s"} in ${shots}`;
  let sub: string;
  if (d.recorded == null || d.lines == null) sub = d.character.slug ? "the script isn't imported, so no lines to count" : "not a character in this project";
  else {
    const more = d.recorded - (d.recorded_before ?? 0);
    const of = `(${d.recorded} of ${d.lines})`;
    sub = more > 0 ? `${more} more line${more === 1 ? "" : "s"} recorded ${of}`
      : more < 0 ? `${-more} fewer line${more === -1 ? "" : "s"} recorded ${of}` : `no new lines recorded ${of}`;
  }
  const to = d.character.slug ? `../characters/${d.character.slug}#dialogue` : d.shots[0] ? `../scenes/${d.shots[0]}` : "";
  return { main, sub, to };
}

/** What "Lip sync again" says before it starts: which take, where it lands, roughly what it costs. */
export function lipSyncAgainText(name: string, shot: string, each: number | null | undefined): string {
  const cost = each != null ? ` On Modal, about ${dollars(each)} (from recent lip syncs).` : " On Modal (CPU), a few cents.";
  return `Lip sync ${name} in ${shot} again, at its start frame? The new one follows the take's audio where the words alone didn't.${cost}`
    + " It comes back as a change to the shot for you to approve; the current one stays until you do.";
}
