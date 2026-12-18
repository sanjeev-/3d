import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { api, type Project } from "../api";
import Mascot from "../Mascot";
import { useMe } from "../main";
import { ago } from "../time";

export function UserMenu() {
  const me = useMe();
  const qc = useQueryClient();
  const nav = useNavigate();
  async function logout() {
    await api("/auth/logout/", { method: "POST" }).catch(() => undefined);
    qc.clear();
    nav("/login");
  }
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
      <span className="mono">{me.data?.username}</span>
      <button className="btn btn-text" onClick={logout}>Log out</button>
    </div>
  );
}

export default function Projects() {
  const projects = useQuery({ queryKey: ["projects"], queryFn: () => api<Project[]>("/projects/") });
  return (
    <main style={{ padding: "40px var(--page-pad) var(--page-pad)", maxWidth: 1400, margin: "0 auto" }}>
      <header style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 56 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
          <Mascot width={64} trail={false} />
          <span style={{ font: "600 22px var(--font-display)", letterSpacing: "-0.03em", color: "var(--ink)" }}>Dolly</span>
        </div>
        <UserMenu />
      </header>
      <div className="section-head">
        <h2>Projects</h2>
        <span className="mono">{projects.data ? `${projects.data.length} films` : ""}</span>
      </div>
      {projects.isError && <p className="error">{(projects.error as Error).message}</p>}
      <div className="grid-cards">
        {projects.data?.map((p) => (
          <Link key={p.slug} to={`/p/${p.slug}`} className="panel card">
            <span className="label">{p.org}</span>
            <h3>{p.title}</h3>
            <span className="muted" style={{ fontSize: 14, marginTop: "auto" }}>
              Revision {p.head_revision ?? "—"} · updated {ago(p.updated)}
            </span>
          </Link>
        ))}
      </div>
      {projects.data?.length === 0 && (
        <p className="muted">No projects yet. Import one with <span className="mono">manage.py import_project</span>.</p>
      )}
    </main>
  );
}
