import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { DRACOLoader } from "three/examples/jsm/loaders/DRACOLoader.js";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { TransformControls } from "three/examples/jsm/controls/TransformControls.js";
import type { SheetCamera, SceneSheet } from "./types";

// The Draft preview (DOLLY.md section 5.3): the scene's GLB in three.js, through a camera built from the Scene sheet
// (not baked into the GLB), so camera edits show instantly. Toon shading from the baked draft colours; outline shells
// (node extras dolly_role="outline") drawn as black front faces, the way Blender's inverted hulls work.
//
// Two views: "camera" looks through the shot camera; "free" orbits the set, and lets you click a character or the
// camera and move or turn it with handles. Edits come back as Blender values (onCamera / onCharacter).

export type CameraState = { location: number[]; rotation_euler: number[]; lens: number };
/** A pending character move: Blender world delta of its rig (x, y, z) and a turn about Z (radians). */
export type CharOffset = { d: number[]; turn: number };

export function cameraState(c: SheetCamera): CameraState {
  return { location: [...c.location], rotation_euler: [...c.rotation_euler], lens: c.lens };
}

type Props = {
  glbUrl: string; sheet: SceneSheet; camera: CameraState; sensor: number; frame: number;
  offsets?: Record<string, CharOffset>;                 // rig object name -> pending move
  mode?: "camera" | "free"; editable?: boolean; cameraEditable?: boolean;
  onCamera?: (c: CameraState) => void; onCharacter?: (rig: string, o: CharOffset) => void; onBegin?: (key: string) => void;
};

const yAxis = new THREE.Vector3(0, 1, 0);

export default function DraftViewer({ glbUrl, sheet, camera, sensor, frame, offsets = {}, mode = "camera", editable = false,
  cameraEditable = false, onCamera, onCharacter, onBegin }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const base = useRef(new Map<THREE.Object3D, { p: THREE.Vector3; q: THREE.Quaternion }>());
  const three = useRef<{ renderer: THREE.WebGLRenderer; scene: THREE.Scene; cam: THREE.PerspectiveCamera; rig: THREE.Group;
    body: THREE.Mesh; helper: THREE.CameraHelper; free: THREE.PerspectiveCamera; orbit: OrbitControls; gizmo: TransformControls;
    mixer?: THREE.AnimationMixer; model?: THREE.Object3D } | null>(null);
  const [status, setStatus] = useState("Loading the Draft…");
  const [selected, setSelected] = useState<string | null>(null);      // "camera" | rig name
  const [tool, setTool] = useState<"translate" | "rotate">("translate");
  const [viewKey, setViewKey] = useState(0);                          // bump to put the free view back
  const latest = useRef({ camera, offsets, onCamera, onCharacter, onBegin, mode, selected });
  latest.current = { camera, offsets, onCamera, onCharacter, onBegin, mode, selected };
  const rigNames = new Set(sheet.characters.map((c) => c.rig).filter(Boolean).map((r) => THREE.PropertyBinding.sanitizeNodeName(r!)));
  const rigByNode = (n: string) => sheet.characters.find((c) => c.rig && THREE.PropertyBinding.sanitizeNodeName(c.rig) === n)?.rig ?? null;

  // set up once per GLB
  useEffect(() => {
    const el = canvas.current!;
    const renderer = new THREE.WebGLRenderer({ canvas: el, antialias: true, preserveDrawingBuffer: true });
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    const scene = new THREE.Scene();
    scene.background = new THREE.Color("#1d1c1a");
    scene.add(new THREE.HemisphereLight(0xfff1e0, 0x2a2622, 1.5));
    const key = new THREE.DirectionalLight(0xffe2c4, 1.3);
    key.position.set(3, 5, 2);
    scene.add(key);
    // Blender is Z-up: Blender-space objects live in a group rotated into three's Y-up
    const zup = new THREE.Group(); zup.rotation.x = -Math.PI / 2; scene.add(zup);
    const rig = new THREE.Group(); zup.add(rig);
    const cam = new THREE.PerspectiveCamera(30, 16 / 9, 0.05, 500); rig.add(cam);
    // a small body to click in the free view (the camera looks along its local -Z)
    const body = new THREE.Mesh(new THREE.BoxGeometry(0.18, 0.14, 0.26), new THREE.MeshBasicMaterial({ color: 0xf2b134 }));
    body.position.z = 0.13; body.visible = false; rig.add(body);
    const helper = new THREE.CameraHelper(cam); helper.visible = false; scene.add(helper);
    const free = new THREE.PerspectiveCamera(40, 16 / 9, 0.05, 500);
    const orbit = new OrbitControls(free, el); orbit.enableDamping = false; orbit.enabled = false;
    orbit.addEventListener("change", () => draw());
    const gizmo = new TransformControls(free, el);
    gizmo.setSize(0.8);
    gizmo.addEventListener("dragging-changed", (e) => {
      orbit.enabled = !(e as unknown as { value: boolean }).value && latest.current.mode === "free";
      if ((e as unknown as { value: boolean }).value) latest.current.onBegin?.(`3d:${latest.current.selected}:${Date.now()}`);
    });
    gizmo.addEventListener("objectChange", () => report());
    scene.add(gizmo);
    three.current = { renderer, scene, cam, rig, body, helper, free, orbit, gizmo };
    const ramp = new THREE.DataTexture(new Uint8Array([95, 95, 95, 255, 190, 190, 190, 255, 255, 255, 255, 255]), 3, 1);
    ramp.minFilter = ramp.magFilter = THREE.NearestFilter; ramp.needsUpdate = true;
    const draco = new DRACOLoader().setDecoderPath("/draco/");
    const t0 = performance.now();
    let disposed = false;
    new GLTFLoader().setDRACOLoader(draco).load(glbUrl, (g) => {
      if (disposed) return;
      g.scene.traverse((o) => {
        const mesh = o as THREE.Mesh;
        if (!mesh.isMesh) return;
        if (o.userData?.dolly_role === "outline") {
          mesh.material = new THREE.MeshBasicMaterial({ color: 0x121211, side: THREE.FrontSide });
          return;
        }
        const toon = (m: THREE.Material) => {
          const std = m as THREE.MeshStandardMaterial;
          return new THREE.MeshToonMaterial({ color: std.color ?? new THREE.Color(0.7, 0.7, 0.7), gradientMap: ramp,
            transparent: std.transparent, opacity: std.opacity, side: std.side });
        };
        mesh.material = Array.isArray(mesh.material) ? mesh.material.map(toon) : toon(mesh.material);
      });
      base.current = new Map();
      scene.add(g.scene);
      const mixer = new THREE.AnimationMixer(g.scene);
      g.animations.forEach((a) => mixer.clipAction(a).play());
      three.current!.mixer = mixer;
      three.current!.model = g.scene;
      setStatus(`Draft · loaded in ${((performance.now() - t0) / 1000).toFixed(1)} s`);
      draw();
    }, undefined, (e) => setStatus("Draft failed to load: " + (e as Error).message));
    const ro = new ResizeObserver(() => draw());
    ro.observe(el);
    return () => { disposed = true; ro.disconnect(); gizmo.dispose(); orbit.dispose(); renderer.dispose(); three.current = null; };
  }, [glbUrl]);   // eslint-disable-line react-hooks/exhaustive-deps

  const node = (rig: string) => three.current?.model?.getObjectByName(THREE.PropertyBinding.sanitizeNodeName(rig)) ?? null;
  const baseOf = (o: THREE.Object3D) => {
    if (!base.current.has(o)) base.current.set(o, { p: o.position.clone(), q: o.quaternion.clone() });
    return base.current.get(o)!;
  };

  // read the gizmo's object back as Blender values
  function report() {
    const t = three.current, L = latest.current;
    if (!t || !L.selected) return;
    if (L.selected === "camera") {
      const r = t.rig.rotation;                               // the rig lives in Blender space (ZYX = Blender XYZ euler)
      L.onCamera?.({ ...L.camera, location: [t.rig.position.x, t.rig.position.y, t.rig.position.z], rotation_euler: [r.x, r.y, r.z] });
      return;
    }
    const o = node(L.selected);
    if (!o) return;
    const b = baseOf(o);
    const d = o.position.clone().sub(b.p);                    // three (x, y, z) -> Blender (x, -z, y)
    const q = o.quaternion.clone().multiply(b.q.clone().invert());
    const turn = 2 * Math.atan2(q.y, q.w);
    L.onCharacter?.(L.selected, { d: [d.x, -d.z, d.y], turn });
  }

  function draw() {
    const t = three.current; const el = canvas.current;
    if (!t || !el) return;
    const w = el.clientWidth, h = el.clientHeight;
    if (el.width !== Math.round(w * t.renderer.getPixelRatio())) t.renderer.setSize(w, h, false);
    if (t.mixer) t.mixer.setTime((frame - sheet.frame_range[0]) / sheet.fps);
    // glTF is Y-up: Blender (x, y, z) -> three (x, z, -y)
    for (const [o, b] of base.current) { o.position.copy(b.p); o.quaternion.copy(b.q); }
    for (const [name, off] of Object.entries(offsets)) {
      const o = node(name);
      if (!o) continue;
      const b = baseOf(o);
      o.position.set(b.p.x + off.d[0], b.p.y + off.d[2], b.p.z - off.d[1]);
      o.quaternion.copy(new THREE.Quaternion().setFromAxisAngle(yAxis, off.turn).multiply(b.q));
    }
    t.rig.position.set(camera.location[0], camera.location[1], camera.location[2]);
    t.rig.rotation.set(camera.rotation_euler[0], camera.rotation_euler[1], camera.rotation_euler[2], "ZYX"); // Blender XYZ euler
    const aspect = sheet.resolution[0] / sheet.resolution[1];
    const hfov = 2 * Math.atan((sensor / 2) / camera.lens);
    t.cam.fov = THREE.MathUtils.radToDeg(2 * Math.atan(Math.tan(hfov / 2) / aspect));
    t.cam.aspect = aspect;
    t.cam.far = mode === "free" ? 4 : 500;                     // a short frustum to draw; through the camera, see everything
    t.cam.updateProjectionMatrix();
    const free = mode === "free";
    t.body.visible = t.helper.visible = free;
    t.helper.update();
    t.gizmo.visible = free && !!selected;
    if (free) {
      t.free.aspect = aspect; t.free.updateProjectionMatrix();
      t.renderer.render(t.scene, t.free);
    } else {
      t.renderer.render(t.scene, t.cam);
    }
  }
  useEffect(draw);

  // entering the free view: start just behind and above the shot camera, looking where it looks
  useEffect(() => {
    const t = three.current;
    if (!t) return;
    t.orbit.enabled = mode === "free";
    if (mode === "free") {
      t.scene.updateMatrixWorld(true);
      const p = new THREE.Vector3(), dir = new THREE.Vector3();
      t.cam.getWorldPosition(p); t.cam.getWorldDirection(dir);
      const target = p.clone().add(dir.clone().multiplyScalar(3.5));
      t.free.position.copy(p.clone().sub(dir.clone().multiplyScalar(2.5)).add(new THREE.Vector3(0, 2.2, 0)));
      t.orbit.target.copy(target); t.orbit.update();
    } else {
      t.gizmo.detach(); setSelected(null);
    }
    draw();
  }, [mode, status, viewKey]);   // eslint-disable-line react-hooks/exhaustive-deps

  // attach the handles to what you selected
  useEffect(() => {
    const t = three.current;
    if (!t) return;
    if (!selected || mode !== "free") { t.gizmo.detach(); draw(); return; }
    const o = selected === "camera" ? t.rig : node(selected);
    if (!o) { t.gizmo.detach(); return; }
    if (selected !== "camera") baseOf(o);
    t.gizmo.attach(o);
    t.gizmo.setMode(tool);
    t.gizmo.setSpace(selected === "camera" && tool === "rotate" ? "local" : "world");
    const chr = selected !== "camera";
    t.gizmo.showX = chr && tool === "rotate" ? false : true;
    t.gizmo.showZ = chr && tool === "rotate" ? false : true;
    t.gizmo.showY = chr ? tool === "rotate" : true;           // characters: slide on the floor, turn about up
    draw();
  }, [selected, tool, mode]);   // eslint-disable-line react-hooks/exhaustive-deps

  // click to select (a click, not the end of an orbit drag)
  const down = useRef<{ x: number; y: number } | null>(null);
  const click = (e: React.PointerEvent) => {
    const t = three.current, el = canvas.current;
    if (!t || !el || mode !== "free" || !editable || !down.current) return;
    if (Math.hypot(e.clientX - down.current.x, e.clientY - down.current.y) > 4 || t.gizmo.dragging) return;
    const r = el.getBoundingClientRect();
    const ray = new THREE.Raycaster();
    ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), t.free);
    const targets: THREE.Object3D[] = [t.body, ...(t.model ? [t.model] : [])];
    for (const hit of ray.intersectObjects(targets, true)) {
      if (hit.object === t.body) { if (cameraEditable) { setSelected("camera"); return; } continue; }
      for (let o: THREE.Object3D | null = hit.object; o; o = o.parent) {
        if (rigNames.has(o.name)) { setSelected(rigByNode(o.name)); return; }
      }
    }
    setSelected(null);
  };

  const label = selected === "camera" ? "Camera" : sheet.characters.find((c) => c.rig === selected)?.name;
  return (
    <div>
      <div style={{ position: "relative" }}>
        <canvas ref={canvas} onPointerDown={(e) => { down.current = { x: e.clientX, y: e.clientY }; }} onPointerUp={click}
          style={{ width: "100%", aspectRatio: `${sheet.resolution[0]} / ${sheet.resolution[1]}`, borderRadius: "var(--radius-view)",
            display: "block", background: "#1d1c1a", cursor: mode === "free" && editable ? "pointer" : "default", touchAction: "none" }} />
        {mode === "free" && (
          <button className="btn" style={{ position: "absolute", right: 10, top: 10, minHeight: 32, padding: "0 12px", background: "var(--sheet)" }}
            onClick={() => setViewKey((k) => k + 1)}>Reset view</button>
        )}
        {mode === "free" && editable && (
          <div style={{ position: "absolute", left: 10, top: 10, display: "flex", gap: 6, alignItems: "center" }}>
            {selected ? <>
              <span className="chip" style={{ background: "var(--sheet)" }}>{label}</span>
              <button className={tool === "translate" ? "btn btn-primary" : "btn"} style={{ minHeight: 32, padding: "0 12px", background: tool === "translate" ? undefined : "var(--sheet)" }} onClick={() => setTool("translate")}>Move</button>
              <button className={tool === "rotate" ? "btn btn-primary" : "btn"} style={{ minHeight: 32, padding: "0 12px", background: tool === "rotate" ? undefined : "var(--sheet)" }} onClick={() => setTool("rotate")}>{selected === "camera" ? "Aim" : "Turn"}</button>
            </> : <span className="chip" style={{ background: "var(--sheet)" }}>Click a character{cameraEditable ? " or the camera (yellow)" : ""} to move it · drag to orbit</span>}
          </div>
        )}
      </div>
      <span className="mono" style={{ display: "block", marginTop: 8 }}>{status}</span>
    </div>
  );
}
