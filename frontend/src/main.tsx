import { QueryClient, QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, NavLink, Navigate, Route, Routes } from "react-router-dom";
import { Loading } from "./components/ui";
import { useApi } from "./hooks/useApi";
import "./index.css";
import Dependencies from "./pages/Dependencies";
import Incidents from "./pages/Incidents";
import Login from "./pages/Login";
import ModelPerformance from "./pages/ModelPerformance";
import Organization from "./pages/Organization";
import Overview from "./pages/Overview";
import PullRequestDetail from "./pages/PullRequestDetail";
import PullRequests from "./pages/PullRequests";
import Settings from "./pages/Settings";
import { ApiError, api, type User } from "./services/api";

const LINKS = [
  ["/overview", "Overview"], ["/pull-requests", "Pull requests"], ["/dependencies", "Dependencies"], ["/incidents", "Incidents"],
  ["/model", "Model"], ["/organization", "Organization"], ["/settings", "Settings"],
];

function App() {
  const client = useQueryClient();
  const { data: user, error } = useApi<User>("/me");
  if (error instanceof ApiError && error.status === 401) return <Login />;
  if (!user) return <main className="p-6"><Loading error={error} /></main>;
  const signOut = () => api("/auth/logout", "POST").then(() => client.resetQueries());
  return (
    <>
      <header className="border-b border-line bg-surface">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-5 gap-y-2 px-4 py-3 sm:px-6">
          <span className="font-semibold">GitRisk AI</span>
          <nav className="flex flex-wrap gap-x-4 gap-y-1" aria-label="Main">
            {LINKS.map(([to, label]) => <NavLink key={to} to={to} className={({ isActive }) => (isActive ? "!text-ink font-medium underline underline-offset-4" : "!text-muted")}>{label}</NavLink>)}
          </nav>
          <button className="ml-auto cursor-pointer text-muted hover:underline" onClick={signOut}>Sign out</button>
        </div>
      </header>
      <Routes>
        <Route path="/overview" element={<Overview />} />
        <Route path="/pull-requests" element={<PullRequests />} />
        <Route path="/pull-requests/:id" element={<PullRequestDetail />} />
        <Route path="/dependencies" element={<Dependencies />} />
        <Route path="/incidents" element={<Incidents />} />
        <Route path="/model" element={<ModelPerformance />} />
        <Route path="/organization" element={<Organization user={user} />} />
        <Route path="/settings" element={<Settings user={user} />} />
        <Route path="*" element={<Navigate to="/overview" replace />} />
      </Routes>
    </>
  );
}

const client = new QueryClient({
  defaultOptions: { queries: { staleTime: 5000, retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 2 } },
});
createRoot(document.getElementById("root")!).render(
  <StrictMode><QueryClientProvider client={client}><BrowserRouter><App /></BrowserRouter></QueryClientProvider></StrictMode>,
);
