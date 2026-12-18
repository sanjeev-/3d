import React from "react";
import ReactDOM from "react-dom/client";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import "./styles.css";
import { api, ApiError, ensureCsrf, type Me } from "./api";
import Login from "./pages/Login";
import Projects from "./pages/Projects";
import ProjectShell from "./pages/ProjectShell";
import Meta from "./pages/Meta";
import Area from "./pages/Area";
import Jobs from "./pages/Jobs";

const qc = new QueryClient({
  defaultOptions: { queries: { retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 2, staleTime: 10_000 } },
});

export function useMe() {
  return useQuery<Me | null>({
    queryKey: ["me"],
    queryFn: () => api<Me>("/auth/me/").catch((e) => {
      if (e instanceof ApiError && e.status === 403) return null;
      throw e;
    }),
    staleTime: 60_000,
  });
}

function RequireLogin({ children }: { children: React.ReactElement }) {
  const me = useMe();
  const loc = useLocation();
  if (me.isLoading) return null;
  if (!me.data) return <Navigate to="/login" replace state={{ from: loc.pathname }} />;
  return children;
}

function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/" element={<RequireLogin><Projects /></RequireLogin>} />
      <Route path="/p/:slug" element={<RequireLogin><ProjectShell /></RequireLogin>}>
        <Route index element={<Navigate to="scenes" replace />} />
        <Route path="meta" element={<Meta />} />
        <Route path="scenes" element={<Area area="scenes" />} />
        <Route path="script" element={<Area area="screenplay" />} />
        <Route path="characters" element={<Area area="characters" />} />
        <Route path="settings" element={<Area area="settings" />} />
        <Route path="style" element={<Area area="style" />} />
        <Route path="jobs" element={<Jobs />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

ensureCsrf().finally(() => {
  ReactDOM.createRoot(document.getElementById("root")!).render(
    <React.StrictMode>
      <QueryClientProvider client={qc}>
        <BrowserRouter><App /></BrowserRouter>
      </QueryClientProvider>
    </React.StrictMode>,
  );
});
