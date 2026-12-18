import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { api, type FileEntry } from "../api";

// Until each view is built, show what the project already holds in that area of its tree.
const VIEWS: Record<string, { title: string; phase: string; about: string }> = {
  scenes: { title: "Scenes", phase: "4", about: "The Scene workspace: script, timeline, plan and Draft / Look / Rendered previews." },
  screenplay: { title: "Script", phase: "3", about: "The screenplay imported from Scrivener, the beat sheet and the script doctor." },
  characters: { title: "Characters", phase: "6", about: "Base models, project characters, the script cross-check and Update character." },
  settings: { title: "Settings", phase: "6", about: "The film's locations and environments, cross-checked against scene headings." },
  style: { title: "Style", phase: "9", about: "Look, base models, materials, palette and the style guide every agent reads." },
};

export default function Area({ area }: { area: string }) {
  const { slug = "" } = useParams();
  const v = VIEWS[area];
  const files = useQuery({ queryKey: ["files", slug, area],
    queryFn: () => api<{ revision: number; files: FileEntry[] }>(`/projects/${slug}/files/?area=${area}`) });
  // group by the first folder below the area (scenes/sh010/..., characters/viktor/...)
  const groups = new Map<string, number>();
  for (const f of files.data?.files ?? []) {
    const key = f.path.split("/")[1] ?? f.path;
    groups.set(key, (groups.get(key) ?? 0) + 1);
  }
  return (
    <div style={{ maxWidth: 960 }}>
      <div className="section-head"><h2>{v.title}</h2><span className="mono">arrives in phase {v.phase}</span></div>
      <p className="muted" style={{ fontSize: 17, maxWidth: 640, marginBottom: 40 }}>{v.about}</p>
      <span className="label">IN THIS PROJECT</span>
      {groups.size === 0 && files.isSuccess && <p className="muted">Nothing here yet.</p>}
      <table className="table">
        <tbody>
          {[...groups].map(([name, n]) => (
            <tr key={name}><td style={{ color: "var(--ink)", fontWeight: 500 }}>{name}</td>
              <td className="mono" style={{ textAlign: "right" }}>{n} file{n === 1 ? "" : "s"}</td></tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
