import { useQuery } from "@tanstack/react-query";
import { Link, NavLink, Outlet, useParams } from "react-router-dom";
import { api, type Job, type Project } from "../api";
import { LoopRow, TakeCircle } from "../doodles";
import DollyLogo from "../PixelSheep";
import { useJobStream } from "../useJobStream";
import { UserMenu } from "./Projects";

// The script is the source of truth: it comes first, and scenes, characters and sets are read against it.
const RAIL: { to: string; label: string }[][] = [
  [{ to: "script", label: "Script" }, { to: "scenes", label: "Scenes" }, { to: "board", label: "Board" }, { to: "changes", label: "What changed" }],
  [{ to: "characters", label: "Characters" }, { to: "sets", label: "Sets" }],
  [{ to: "style", label: "Style" }],
  [{ to: "jobs", label: "Jobs" }],
];

export function useProject(slug: string) {
  return useQuery({ queryKey: ["project", slug], queryFn: () => api<Project>(`/projects/${slug}/`) });
}

export function useProjectJobs(slug: string) {
  return useQuery({ queryKey: ["jobs", slug], queryFn: () => api<Job[]>(`/jobs/?project=${slug}`), refetchInterval: 30_000 });
}

export default function ProjectShell() {
  const { slug = "" } = useParams();
  const project = useProject(slug);
  const jobs = useProjectJobs(slug);
  useJobStream(true);
  const running = jobs.data?.filter((j) => j.status === "running" || j.status === "queued").length ?? 0;
  const stuck = jobs.data?.filter((j) => j.status === "stuck").length ?? 0;

  return (
    <div className="shell">
      <header className="topbar">
        <div style={{ display: "flex", alignItems: "center", gap: 16 }}>
          <Link to="/" title="All projects"><DollyLogo px={2} width={72} /></Link>
          <Link to="meta" className="project-name" title="Project details">{project.data?.title ?? slug}</Link>
        </div>
        <div className="right">
          {stuck > 0 && <Link to="jobs" className="chip"><span className="dot" />{stuck} stuck</Link>}
          {running > 0 && <Link to="jobs" className="chip mist"><LoopRow label="Jobs running" />{running} running</Link>}
          <Link to="/" className="btn btn-text">All projects</Link>
          <UserMenu />
        </div>
      </header>
      <nav className="rail" aria-label="Project">
        {RAIL.map((group, gi) => (
          <div key={gi} className={gi ? "group" : undefined}>
            {group.map((item) => (
              <NavLink key={item.to} to={item.to} className={({ isActive }) => "rail-item" + (isActive ? " active" : "")}>
                {({ isActive }) => <span className="take">{isActive && <TakeCircle />}{item.label}</span>}
              </NavLink>
            ))}
          </div>
        ))}
      </nav>
      <main className="workspace">
        {project.isError ? <p className="error">{(project.error as Error).message}</p> : <Outlet />}
      </main>
    </div>
  );
}
