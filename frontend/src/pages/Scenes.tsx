import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { api, blobStreamUrl, blobUrl } from "../api";
import DraftViewer, { cameraState, type CameraState } from "../scene/DraftViewer";
import Plan from "../scene/Plan";
import Timeline from "../scene/Timeline";
import type { SceneDetail, SceneItem } from "../scene/types";
import { useJobStream } from "../useJobStream";

const STATUS: Record<SceneItem["status"], string> = {
  ready: "Ready", preparing: "Preparing…", "not prepared": "Not prepared", "no .blend": "No .blend",
};

export function ScenesList() {
  const { slug = "" } = useParams();
  useJobStream(true);
  const list = useQuery({ queryKey: ["scenes", slug], queryFn: () => api<{ items: SceneItem[]; script_imported: boolean }>(`/projects/${slug}/scenes/`),
    refetchInterval: (q) => (q.state.data?.items.some((i) => i.preparing) ? 8000 : 30000) });
  return (
    <div>
      <div className="section-head"><h2>Scenes</h2><span className="mono">{list.data ? `${list.data.items.length} scene files` : ""}</span></div>
      {list.isError && <p className="error">{(list.error as Error).message}</p>}
      {list.data?.items.length === 0 && <p className="muted">No scene files yet (scenes/&lt;name&gt;/&lt;name&gt;.blend).</p>}
      <div className="grid-cards" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(360px, 1fr))" }}>
        {list.data?.items.map((s) => (
          <Link key={s.slug} to={s.slug} className="panel card" style={{ padding: 16, gap: 10 }}>
            {s.thumb ? <img src={blobUrl(slug, s.thumb)} alt={`${s.name} thumbnail`} style={{ width: "100%", aspectRatio: "16 / 9", objectFit: "cover",
              borderRadius: "var(--radius-view)", border: "var(--hairline)", display: "block", background: "#1d1c1a" }} />
              : <div style={{ width: "100%", aspectRatio: "16 / 9", borderRadius: "var(--radius-view)", border: "var(--hairline)",
                  display: "grid", placeItems: "center", background: "var(--paper)" }}>
                  <span className="muted" style={{ fontSize: 14 }}>{s.preparing ? "Preparing the scene… (about 2 min)" : STATUS[s.status]}</span></div>}
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <h3 style={{ fontSize: 20 }}>{s.name}</h3>
              <span className="chip">{s.preparing ? <span className="dot ink pulse" /> : <span className={`dot ${s.status === "ready" ? "ink" : "pencil"}`} />}{STATUS[s.status]}</span>
            </div>
            <span className="muted" style={{ fontSize: 14 }}>
              {s.script_scenes.length ? s.script_scenes.map((x) => `${x.order + 1}. ${x.heading}`).join(" · ") : "Not linked to the script yet"}
            </span>
          </Link>
        ))}
      </div>
    </div>
  );
}

export function SceneWorkspace() {
  const { slug = "", item = "" } = useParams();
  const qc = useQueryClient();
  useJobStream(true);
  const q = useQuery({ queryKey: ["scene", slug, item], queryFn: () => api<SceneDetail>(`/projects/${slug}/scenes/${item}/`),
    refetchInterval: (x) => (x.state.data && !x.state.data.sheet_data ? 8000 : false) });
  const d = q.data, sheet = d?.sheet_data;
  const [frame, setFrame] = useState(1);
  const [camName, setCamName] = useState<string | null>(null);
  useEffect(() => { if (sheet) { setFrame(Math.round((sheet.frame_range[0] + sheet.frame_range[1]) / 4)); } }, [sheet?.scene]);   // eslint-disable-line react-hooks/exhaustive-deps
  // which camera: the one you picked, else the shot under the playhead, else the scene camera
  const shotCam = sheet?.shots.find((s) => frame >= s.start && frame <= s.end)?.camera;
  const cam = useMemo(() => sheet?.cameras.find((c) => c.name === (camName ?? shotCam)) ?? sheet?.cameras.find((c) => c.active) ?? sheet?.cameras[0],
    [sheet, camName, shotCam]);
  const camState: CameraState | null = cam ? cameraState(cam) : null;
  const link = useMutation({
    mutationFn: (ids: string[]) => api(`/projects/${slug}/scenes/${item}/links/`, { method: "PUT", json: { script_scenes: ids } }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["scene", slug, item] }); qc.invalidateQueries({ queryKey: ["scenes", slug] }); },
  });
  if (q.isLoading) return null;
  if (!d) return <p className="error">{(q.error as Error)?.message ?? "Scene not found"}</p>;
  return (
    <div>
      <div className="section-head">
        <div><Link to=".." relative="path" className="mono">← Scenes</Link>
          <h2 style={{ marginTop: 6 }}>{d.name}{d.script_scenes[0] ? <span className="muted" style={{ fontSize: 22 }}> · {d.script_scenes[0].heading}</span> : null}</h2></div>
        <span className="mono">{d.blend}{sheet ? ` · ${sheet.frame_range[1] - sheet.frame_range[0] + 1} f · ${sheet.fps} fps` : ""}</span>
      </div>
      {!sheet ? <p className="muted">{d.preparing ? "Preparing the scene (scene sheet, Draft and thumbnail). This takes about two minutes the first time." : "This scene isn't prepared yet."}</p> : (
        <>
          <div className="workspace-grid">
            <section className="panel" style={{ padding: 16 }}>
              <span className="label">SCRIPT</span>
              {d.script.length ? (
                <div className="script-col">{d.script.flatMap((sc) => sc.elements.map((e, i) => <p key={sc.id + i} className={`el ${e.type}`}>{e.text}</p>))}</div>
              ) : (
                <div>
                  <p className="muted" style={{ fontSize: 14 }}>Which screenplay scene is this?</p>
                  {d.script_choices.length ? (
                    <select className="select" style={{ width: "100%" }} value="" onChange={(e) => e.target.value && link.mutate([e.target.value])}>
                      <option value="">Link a script scene…</option>
                      {d.script_choices.map((c) => <option key={c.id} value={c.id}>{c.order + 1}. {c.heading}</option>)}
                    </select>
                  ) : <p className="muted" style={{ fontSize: 14 }}>Import the screenplay first (Script → Import from Scrivener).</p>}
                </div>
              )}
            </section>
            <section className="panel" style={{ padding: 16 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10, gap: 12 }}>
                <span className="label" style={{ margin: 0 }}>DRAFT · THROUGH</span>
                <select className="select" value={cam?.name ?? ""} onChange={(e) => setCamName(e.target.value || null)}>
                  <option value="">Follow the shot</option>
                  {sheet.cameras.map((c) => <option key={c.name} value={c.name}>{c.name} · {c.lens} mm</option>)}
                </select>
              </div>
              {d.glb && camState && <DraftViewer glbUrl={blobStreamUrl(slug, d.glb)} sheet={sheet} camera={camState} sensor={cam!.sensor_width} frame={frame} />}
              <p className="muted" style={{ fontSize: 13, marginBottom: 0 }}>Draft is for blocking and framing: shapes and flat colours. The true look (EEVEE) and editing arrive next.</p>
            </section>
            <section className="panel" style={{ padding: 16 }}>
              <span className="label">PLAN</span>
              {camState && cam && <Plan sheet={sheet} camera={camState} sensor={cam.sensor_width} cameraName={cam.name} />}
              {cam && <p className="mono" style={{ marginTop: 10 }}>{cam.name} · {cam.lens} mm{cam.dof.enabled ? ` · f/${cam.dof.f_stop}` : ""}{cam.dof.focus_bone ? ` · focus ${cam.dof.focus_bone}` : ""}</p>}
              {cam && !cam.web_editable && <p className="muted" style={{ fontSize: 13 }}>Edit this camera in Blender ({cam.edit_in_blender_reasons.join(", ")}).</p>}
            </section>
          </div>
          <section className="panel" style={{ padding: 16, marginTop: 24 }}>
            <span className="label">TIMELINE</span>
            <Timeline sheet={sheet} frame={frame} setFrame={setFrame} />
          </section>
        </>
      )}
    </div>
  );
}
