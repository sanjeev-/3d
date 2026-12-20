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
import Jobs from "./pages/Jobs";
import Script from "./pages/Script";
import { ProductionDetail, ProductionList } from "./pages/Production";
import { SceneWorkspace, ScenesList } from "./pages/Scenes";
import Board from "./pages/Board";
import Changes from "./pages/Changes";
import { ShotEditor } from "./pages/Shots";
import Style from "./pages/Style";
import CharacterReview from "./pages/CharacterReview";

const qc = new QueryClient({
  defaultOptions: { queries: { retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 2, staleTime: 10_000 } },
});

export function useMe() {
  return useQuery<Me | null>({
    queryKey: ["me"],
    queryFn: async () => {
      const me = await api<Me>("/auth/me/");
      return me.authenticated ? me : null;
    },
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
        <Route index element={<Navigate to="script" replace />} />
        <Route path="meta" element={<Meta />} />
        <Route path="scenes" element={<ScenesList />} />
        <Route path="board" element={<Board />} />
        <Route path="changes" element={<Changes />} />
        <Route path="scenes/:item" element={<SceneWorkspace />} />
        <Route path="scenes/script/:sceneId" element={<ShotEditor />} />
        <Route path="script" element={<Script />} />
        <Route path="characters" element={<ProductionList area="characters" />} />
        <Route path="characters/:item" element={<ProductionDetail area="characters" />} />
        <Route path="sets" element={<ProductionList area="sets" />} />
        <Route path="sets/:item" element={<ProductionDetail area="sets" />} />
        <Route path="style" element={<Style />} />
        <Route path="style/base/:type" element={<CharacterReview />} />
        <Route path="characters/:item/review" element={<CharacterReview />} />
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
