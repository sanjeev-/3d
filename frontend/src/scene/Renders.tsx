import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, blobUrl } from "../api";
import { ensurePaired, helper } from "../helperClient";
import { SyncedVideos } from "../Review";
import { okToSpend, useBudget } from "../budget";

export type RenderRow = { id: number; shot: string; quality: "preview" | "final"; first: number; last: number; fps: number;
  status: string; progress: number | null; message: string; error: string; stale: boolean; created: string; on_twos: boolean;
  outputs: { mp4?: string; mov?: string; wav?: string | null; poster?: string; mov_bytes?: number; width?: number; height?: number } };
const RUN = ["queued", "running", "stuck"];

/** The shot's renders: Preview (half size, fast) or Final, an MP4 to watch here, a ProRes .mov for Resolve. */
export default function Renders({ slug, shot }: { slug: string; shot: string }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["renders", slug, shot], queryFn: () => api<RenderRow[]>(`/projects/${slug}/shots/${shot}/renders/`),
    refetchInterval: (x) => (x.state.data?.some((r) => RUN.includes(r.status)) ? 4000 : false) });
  const style = useQuery({ queryKey: ["style", slug], queryFn: () => api<{ style: { settings: { animate_on_twos: boolean } } }>(`/projects/${slug}/style/`), staleTime: 60_000 });
  const [onTwos, setOnTwos] = useState(false);
  const styleTwos = style.data?.style.settings.animate_on_twos ?? false;
  useEffect(() => setOnTwos(styleTwos), [styleTwos]);
  const go = useMutation({ mutationFn: (quality: string) => api<RenderRow[]>(`/projects/${slug}/shots/${shot}/renders/`, { json: { quality, on_twos: onTwos } }),
    onSuccess: (d) => { qc.setQueryData(["renders", slug, shot], d); qc.invalidateQueries({ queryKey: ["scenes", slug] }); } });
  const budget = useBudget(slug).data;
  const rows = q.data ?? [];
  const latest = rows.find((r) => r.outputs.mp4);
  const running = rows.filter((r) => RUN.includes(r.status));
  // compare two renders side by side (the shot's render history), oldest on the left
  const [cmp, setCmp] = useState<number[]>([]);
  const [all, setAll] = useState(false);
  const pick = (id: number, on: boolean) => setCmp(on ? [...cmp.filter((x) => x !== id), id].slice(-2) : cmp.filter((x) => x !== id));
  const pair = rows.filter((r) => cmp.includes(r.id) && r.outputs.mp4).sort((a, b) => a.created.localeCompare(b.created));
  const side = (r: RenderRow) => ({ label: `${r.quality} · ${new Date(r.created).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}${r.stale ? " · out of date" : ""}`,
    mp4: r.outputs.mp4!, poster: r.outputs.poster });
  return (
    <div>
    {pair.length === 2 && (
      <div style={{ marginBottom: 20 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
          <span className="label" style={{ margin: 0 }}>COMPARING TWO RENDERS · OLDER LEFT</span>
          <button className="btn btn-text" onClick={() => setCmp([])}>Close</button>
        </div>
        <SyncedVideos slug={slug} sides={[side(pair[0]), side(pair[1])]} fps={pair[1].fps || 24} />
      </div>
    )}
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1.3fr) minmax(0, 1fr)", gap: 20 }}>
      <div>
        {latest ? <video key={latest.id} controls preload="metadata" poster={latest.outputs.poster ? blobUrl(slug, latest.outputs.poster, "png") : undefined}
          src={blobUrl(slug, latest.outputs.mp4!, "mp4")} style={{ width: "100%", borderRadius: "var(--radius-view)", background: "#000" }} />
          : <div style={{ aspectRatio: "16 / 9", borderRadius: "var(--radius-view)", border: "1px dashed var(--chalk)", display: "grid", placeItems: "center" }}>
              <span className="muted" style={{ fontSize: 14 }}>No render yet</span></div>}
      </div>
      <div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button className="btn" disabled={go.isPending} onClick={() => okToSpend(budget, "a preview render") && go.mutate("preview")} title="Half size, 16 samples: for checking motion and timing">Render preview</button>
          <button className="btn btn-primary" disabled={go.isPending} onClick={() => okToSpend(budget, "a final render") && go.mutate("final")} title="The shot's full resolution and samples">Render final</button>
        </div>
        <label style={{ display: "flex", gap: 8, alignItems: "center", fontSize: 14, marginTop: 10 }}>
          <input type="checkbox" checked={onTwos} onChange={(e) => setOnTwos(e.target.checked)} />
          <span>Animate on twos <span className="muted">({styleTwos ? "on" : "off"} in Style · every other frame is rendered and held for two)</span></span>
        </label>
        {(go.error as Error | null) && <p className="error" style={{ fontSize: 13 }}>{(go.error as Error).message}</p>}
        <p className="muted" style={{ fontSize: 13 }}>EEVEE on Modal GPUs, in chunks: about 2 minutes to start, then a few seconds a frame.
          Each render gives an MP4 to watch here and a ProRes .mov with the audio for DaVinci Resolve.</p>
        <table className="table"><tbody>
          {rows.slice(0, all ? rows.length : 6).map((r) => (
            <tr key={r.id}>
              <td style={{ width: 28 }}>{r.outputs.mp4 && <input type="checkbox" checked={cmp.includes(r.id)} onChange={(e) => pick(r.id, e.target.checked)}
                aria-label={`Compare the ${r.quality} render of ${new Date(r.created).toLocaleString()}`} />}</td>
              <td style={{ textTransform: "capitalize" }}>{r.quality}{r.on_twos ? <span className="mono" style={{ textTransform: "none" }}> · on twos</span> : null}</td>
              <td className="mono">{r.first}–{r.last}</td>
              <td>{RUN.includes(r.status) ? <span className="chip"><span className="dot ink pulse" />{r.message || "Queued"}</span>
                : r.outputs.mov ? <span className="chip"><span className={`dot ${r.stale ? "" : "ink"}`} />{r.stale ? "Out of date" : "Done"}</span>
                : <span className="error" style={{ fontSize: 13 }}>{r.error || r.status}</span>}</td>
              <td style={{ textAlign: "right" }}>{r.outputs.mov && <a className="btn btn-text" href={blobUrl(slug, r.outputs.mov, "mov")} download={`${shot}_${r.quality}.mov`}>.mov</a>}</td>
            </tr>
          ))}
        </tbody></table>
        {rows.length > 6 && <button className="btn btn-text" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${rows.length} renders`}</button>}
        {rows.filter((r) => r.outputs.mp4).length > 1 && pair.length < 2 && <p className="muted" style={{ fontSize: 12 }}>Tick two renders to compare them side by side.</p>}
        {running.length > 0 && <p className="muted" style={{ fontSize: 12 }}>You can leave this page; renders keep going.</p>}
      </div>
    </div>
    </div>
  );
}

/** Download a scene's renders and write a timeline for DaVinci Resolve (FCPXML + EDL) on this Mac. */
export function ExportToResolve({ slug, sceneId }: { slug: string; sceneId: string }) {
  const [s, setS] = useState<{ busy?: boolean; msg?: string; err?: string }>({});
  const run = async () => {
    setS({ busy: true, msg: "Downloading the renders…" });
    try {
      await ensurePaired();
      const r = await helper<{ folder: string; shots: number; missing: string[]; stale: string[]; previews: string[] }>("/export", { project: slug, scene_id: sceneId });
      const notes = [r.missing.length && `${r.missing.length} shot(s) have no render yet`, r.previews.length && `${r.previews.length} are previews`,
        r.stale.length && `${r.stale.length} are out of date`].filter(Boolean).join(", ");
      setS({ msg: `${r.shots} shot(s) in ${r.folder.replace(/^.*\/Dolly\//, "~/Dolly/")}. In Resolve: File → Import → Timeline, and pick the .fcpxml.${notes ? ` (${notes}.)` : ""}` });
    } catch (e) { setS({ err: (e as Error).message }); }
  };
  return (
    <span style={{ display: "inline-flex", flexDirection: "column", alignItems: "flex-end", gap: 2 }}>
      <button className="btn btn-text" onClick={run} disabled={s.busy}>{s.busy ? "Exporting…" : "Export to Resolve"}</button>
      {s.msg && <span className="muted" style={{ fontSize: 12, maxWidth: 420, textAlign: "right" }}>{s.msg}</span>}
      {s.err && <span className="error" style={{ fontSize: 12, maxWidth: 420, textAlign: "right" }}>{s.err}</span>}
    </span>
  );
}
