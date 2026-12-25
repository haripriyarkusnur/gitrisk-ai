import { QueryClient, QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import { StrictMode, useState } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, NavLink, Navigate, Route, Routes, useNavigate } from "react-router-dom";
import { Icon, Logo } from "./components/icons";
import { JumpTo } from "./components/JumpTo";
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
  ["/overview", "Overview", "overview"], ["/pull-requests", "Analyze", "pulls"], ["/dependencies", "Dependencies", "graph"],
  ["/incidents", "Incidents", "incidents"], ["/model", "Model", "model"], ["/organization", "Organization", "organization"], ["/settings", "Settings", "settings"],
];

type Theme = "dark" | "light";
const savedTheme = (): Theme => (localStorage.getItem("theme") === "light" ? "light" : "dark");
document.documentElement.dataset.theme = savedTheme();

function App() {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [theme, setTheme] = useState(savedTheme);
  const other: Theme = theme === "dark" ? "light" : "dark";
  function switchTheme() {
    localStorage.setItem("theme", other);
    document.documentElement.dataset.theme = other;
    setTheme(other);
  }
  const client = useQueryClient();
  const { data: user, error } = useApi<User>("/me");
  if (error instanceof ApiError && error.status === 401) return <Login />;
  if (!user) return <main className="p-6"><Loading error={error} /></main>;
  const signOut = () => api("/auth/logout", "POST").then(() => { navigate("/overview"); return client.resetQueries(); });
  return (
    <div className="lg:grid lg:min-h-screen lg:grid-cols-[15rem_minmax(0,1fr)]">
      <header className="on-deep sticky top-0 z-30 border-b border-white/10 bg-deep/95 px-4 py-3 text-deep-muted backdrop-blur lg:flex lg:h-screen lg:flex-col lg:gap-8 lg:border-r lg:border-b-0 lg:px-3 lg:py-6">
        <div className="flex items-center justify-between lg:px-3">
          <Logo />
          <button className="cursor-pointer rounded-lg border border-white/15 px-3 py-1.5 font-medium text-white lg:hidden" aria-expanded={open} aria-controls="menu" onClick={() => setOpen(!open)}>{open ? "Close" : "Menu"}</button>
        </div>
        <div id="menu" className={`${open ? "flex" : "hidden"} max-h-[calc(100dvh-4rem)] flex-col gap-4 overflow-y-auto pt-4 lg:flex lg:max-h-none lg:flex-1 lg:pt-0`}>
          <JumpTo pages={LINKS} />
          <nav className="grid gap-1 sm:grid-cols-2 lg:grid-cols-1" aria-label="Main">
            {LINKS.map(([to, label, icon]) => (
              <NavLink key={to} to={to} onClick={() => setOpen(false)} className={({ isActive }) => `flex items-center gap-3 rounded-xl px-3 py-2.5 font-medium transition-colors hover:no-underline ${isActive ? "bg-[linear-gradient(180deg,#2c4fae,#1d3578)] !text-white shadow-[0_1px_0_rgb(255_255_255/0.2)_inset,0_10px_20px_-12px_#000]" : "!text-deep-muted hover:bg-white/5 hover:!text-white"}`}>
                <Icon name={icon} />{label}
              </NavLink>
            ))}
          </nav>
          <div className="border-t border-white/10 px-3 pt-4 pb-1 lg:mt-auto">
            <div className="font-medium text-white">{user.name}</div>
            <div className="text-xs break-words">{user.organization}</div>
            <div className="mt-3 flex justify-between gap-3">
              <button className="cursor-pointer rounded hover:text-white" onClick={switchTheme}>{other === "light" ? "Light colors" : "Dark colors"}</button>
              <button className="cursor-pointer rounded hover:text-white" onClick={signOut}>Sign out</button>
            </div>
          </div>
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
    </div>
  );
}

const client = new QueryClient({
  defaultOptions: { queries: { staleTime: 5000, retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 2 } },
});
createRoot(document.getElementById("root")!).render(
  <StrictMode><QueryClientProvider client={client}><BrowserRouter><App /></BrowserRouter></QueryClientProvider></StrictMode>,
);
