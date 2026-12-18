// The Scene sheet as produced by dolly_core/blender/scene_sheet.py.
export type KeySummary = { action: string; range: [number, number] | null; keys: number[] | null; key_count: number; paths: string[] } | null;
export type SheetCamera = {
  name: string; active: boolean; location: number[]; rotation_euler: number[]; rotation_mode: string; lens: number;
  sensor_width: number; sensor_fit: string; clip: number[];
  dof: { enabled: boolean; f_stop: number; focus_object: string | null; focus_bone: string | null; focus_distance: number };
  move: "static" | "animated"; keys: KeySummary; lens_keys: KeySummary; web_editable: boolean; edit_in_blender_reasons: string[];
};
export type Shot = { camera: string; start: number; end: number; implicit: boolean };
export type Clip = { kind: "action" | "nla"; name: string; range: [number, number] | null; track?: string; muted?: boolean };
export type SheetCharacter = { collection: string; name: string; rig: string | null; source: string; library: string | null;
  mark: number[] | null; clips: Clip[]; face_animation: string[] };
export type Footprint = { name: string; min: [number, number]; max: [number, number]; z: [number, number]; floor: boolean; linked: boolean };
export type SceneSheet = {
  scene: string; fps: number; frame_range: [number, number]; resolution: [number, number]; engine: string; libraries: string[];
  cameras: SheetCamera[]; shots: Shot[]; characters: SheetCharacter[];
  sound: { name: string; file: string | null; channel: number; start: number; end: number; muted: boolean }[];
  plan: { objects: Footprint[] };
};
export type SceneItem = {
  slug: string; name: string; blend: string | null; target: string; source: string | null; thumb: string | null;
  sheet: string | null; glb: string | null; preparing: boolean; status: "ready" | "preparing" | "not prepared" | "no .blend";
  script_scenes: { id: string; order: number; heading: string }[]; spec: Record<string, unknown>;
};
export type SceneDetail = SceneItem & {
  sheet_data: SceneSheet | null;
  script: { id: string; order: number; heading: string; elements: { type: string; text: string }[] }[];
  script_choices: { id: string; order: number; heading: string }[];
};
