/** A recording sheet for a character's lines (VISION.md: voices and dialogue, "recording … lines from the script"):
 *  the script's own words in script order, grouped by scene and shot, each with its parenthetical and the line it
 *  answers, and how long its shot is, for a recording session. Nothing is written or chosen here. */

export type SheetLine = {
  scene_number: number; heading: string; element: number; cue: string; extension: string; parenthetical: string; text: string;
  before?: { cue: string; text: string } | null;
  shot: { slug: string; seconds?: number | null; timed?: boolean } | null;
  takes: { heard: number }[];
};

export const recorded = (l: Pick<SheetLine, "takes">) => l.takes.some((t) => t.heard > 0);

/** Plain text, ready to print or send: ``all`` includes lines that already have a recorded take. */
export function recordingSheet(name: string, lines: SheetLine[], { all = false, project = "" } = {}): string {
  const todo = all ? lines : lines.filter((l) => !recorded(l));
  const head = [`${name} · recording sheet${project ? ` · ${project}` : ""}`,
    all ? `${lines.length} line${lines.length === 1 ? "" : "s"}, ${lines.filter(recorded).length} already recorded`
        : `${todo.length} line${todo.length === 1 ? "" : "s"} without a recorded take (of ${lines.length})`];
  const out = [...head, ""];
  let scene = -1, shot: string | null | undefined = undefined;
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
    if (l.before) out.push(`      ${l.before.cue}: ${l.before.text}`);
    out.push(`    ${name.toUpperCase()}${l.extension ? ` (${l.extension})` : ""}${l.parenthetical ? ` ${l.parenthetical}` : ""}${recorded(l) && all ? "  [recorded]" : ""}`);
    out.push(`    ${l.text}`);
  }
  if (!todo.length) out.push("Every line has a recorded take.");
  return out.join("\n").replace(/\n{3,}/g, "\n\n") + "\n";
}
