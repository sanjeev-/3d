import { FormEvent, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { api, ApiError, ensureCsrf, type Me } from "../api";
import DollyLogo from "../PixelSheep";
import { useMe } from "../main";

export default function Login() {
  const me = useMe();
  const qc = useQueryClient();
  const nav = useNavigate();
  const from = (useLocation().state as { from?: string } | null)?.from ?? "/";
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  if (me.data) return <Navigate to={from} replace />;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      const data = await api<Me>("/auth/login/", { json: { username, password } });
      await ensureCsrf();                                 // Django rotates the token on login
      qc.setQueryData(["me"], data);
      nav(from, { replace: true });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't reach Dolly. Is the backend running?");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main style={{ minHeight: "100%", display: "grid", gridTemplateColumns: "1.1fr 1fr", alignItems: "center",
      gap: 72, padding: "var(--page-pad)" }}>
      <section>
        <DollyLogo px={9} width={460} />
        <h1 style={{ marginTop: 32 }}>Dolly</h1>
        <p className="muted" style={{ fontSize: 17, maxWidth: 420, marginTop: 12 }}>
          Scenes, script, characters and every take of your film, in one place.
          <span className="mono" style={{ display: "block", marginTop: 8 }}>hover the sheep</span>
        </p>
      </section>
      <form onSubmit={submit} className="panel" style={{ padding: 36, maxWidth: 420, width: "100%" }}>
        <h3 style={{ marginBottom: 24 }}>Log in</h3>
        <label className="field"><span>Username</span>
          <input autoFocus autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} />
        </label>
        <label className="field"><span>Password</span>
          <input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
        {error && <p className="error">{error}</p>}
        <button className="btn btn-primary" disabled={busy || !username || !password} style={{ width: "100%" }}>
          {busy ? "Logging in" : "Log in"}
        </button>
      </form>
    </main>
  );
}
