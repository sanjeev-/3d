import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { DRACOLoader } from "three/examples/jsm/loaders/DRACOLoader.js";
import type { SheetCamera, SceneSheet } from "./types";

// The Draft preview (DOLLY.md section 5.3): the scene's GLB in three.js, through a camera built from the Scene sheet
// (not baked into the GLB), so camera edits show instantly. Toon shading from the baked draft colours; outline shells
// (node extras dolly_role="outline") drawn as black front faces, the way Blender's inverted hulls work.

export type CameraState = { location: number[]; rotation_euler: number[]; lens: number };

export function cameraState(c: SheetCamera): CameraState {
  return { location: [...c.location], rotation_euler: [...c.rotation_euler], lens: c.lens };
}

/** offsets: pending mark moves, Blender object name -> world delta in Blender coordinates (x, y, z). */
export default function DraftViewer({ glbUrl, sheet, camera, sensor, frame, offsets = {} }:
  { glbUrl: string; sheet: SceneSheet; camera: CameraState; sensor: number; frame: number; offsets?: Record<string, number[]> }) {
  const base = useRef(new Map<THREE.Object3D, THREE.Vector3>());
  const canvas = useRef<HTMLCanvasElement>(null);
  const three = useRef<{ renderer: THREE.WebGLRenderer; scene: THREE.Scene; cam: THREE.PerspectiveCamera;
    rig: THREE.Group; mixer?: THREE.AnimationMixer } | null>(null);
  const [status, setStatus] = useState("Loading the Draft…");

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
    three.current = { renderer, scene, cam, rig };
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
      setStatus(`Draft · loaded in ${((performance.now() - t0) / 1000).toFixed(1)} s`);
    }, undefined, (e) => setStatus("Draft failed to load: " + (e as Error).message));
    const ro = new ResizeObserver(() => draw());
    ro.observe(el);
    return () => { disposed = true; ro.disconnect(); renderer.dispose(); three.current = null; };
  }, [glbUrl]);   // eslint-disable-line react-hooks/exhaustive-deps

  function draw() {
    const t = three.current; const el = canvas.current;
    if (!t || !el) return;
    const w = el.clientWidth, h = el.clientHeight;
    if (el.width !== Math.round(w * t.renderer.getPixelRatio())) t.renderer.setSize(w, h, false);
    if (t.mixer) t.mixer.setTime((frame - sheet.frame_range[0]) / sheet.fps);
    // glTF is Y-up: Blender (x, y, z) -> three (x, z, -y)
    for (const [o, p] of base.current) o.position.copy(p);
    for (const [name, d] of Object.entries(offsets)) {
      const o = t.scene.getObjectByName(THREE.PropertyBinding.sanitizeNodeName(name));
      if (!o) continue;
      if (!base.current.has(o)) base.current.set(o, o.position.clone());
      const p = base.current.get(o)!;
      o.position.set(p.x + d[0], p.y + d[2], p.z - d[1]);
    }
    t.rig.position.set(camera.location[0], camera.location[1], camera.location[2]);
    t.rig.rotation.set(camera.rotation_euler[0], camera.rotation_euler[1], camera.rotation_euler[2], "ZYX"); // Blender XYZ euler
    const aspect = sheet.resolution[0] / sheet.resolution[1];
    const hfov = 2 * Math.atan((sensor / 2) / camera.lens);
    t.cam.fov = THREE.MathUtils.radToDeg(2 * Math.atan(Math.tan(hfov / 2) / aspect));
    t.cam.aspect = aspect;
    t.cam.updateProjectionMatrix();
    t.renderer.render(t.scene, t.cam);
  }
  useEffect(draw);

  return (
    <div>
      <canvas ref={canvas} style={{ width: "100%", aspectRatio: `${sheet.resolution[0]} / ${sheet.resolution[1]}`,
        borderRadius: "var(--radius-view)", display: "block", background: "#1d1c1a" }} />
      <span className="mono" style={{ display: "block", marginTop: 8 }}>{status}</span>
    </div>
  );
}
