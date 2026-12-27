import { useCallback, useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { api, Status } from "./api";
import { ActivityIndicator, ActivityProvider } from "./components/Activity";
import { useApi } from "./components/ui";
import Channels from "./pages/Channels";
import Dashboard from "./pages/Dashboard";
import Formats from "./pages/Formats";
import Guide from "./pages/Guide";
import Login from "./pages/Login";
import Settings from "./pages/Settings";
import Espn from "./pages/Espn";
import Tmdb from "./pages/Tmdb";
import Setup from "./pages/Setup";
import Rules from "./pages/Rules";
import Sources from "./pages/Sources";
import Logo from "./components/Logo";

const NAV = [
  { to: "/", label: "Dashboard" },
  { to: "/guide", label: "Guide" },
  { to: "/channels", label: "Channels" },
  { to: "/formats", label: "Formats" },
  { to: "/rules", label: "Rules" },
  { to: "/sources", label: "Sources" },
  { to: "/espn", label: "ESPN" },
  { to: "/tmdb", label: "TMDB" },
  { to: "/settings", label: "Settings" },
];

/** A red count on Sources while any enabled source is failing or stale. */
function SourcesDown() {
  const { data } = useApi<{ down: number }>("/api/sources/problems", 30000);
  if (!data?.down) return null;
  return <span className="nav-count" title={`${data.down} source${data.down === 1 ? "" : "s"} failing or out of date`}>{data.down}</span>;
}

export default function App() {
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api.get<Status>("/api/status").then(
      (s) => (setStatus(s), setError(null)),
      (e) => setError(e.message),
    );
  }, []);

  useEffect(() => {
    load();
    const onUnauthorized = () => load();
    window.addEventListener("epgagg:unauthorized", onUnauthorized);
    window.addEventListener("epgagg:status", onUnauthorized); // settings saved: TMDB or ESPN turned on or off, logos for another background
    return () => {
      window.removeEventListener("epgagg:unauthorized", onUnauthorized);
      window.removeEventListener("epgagg:status", onUnauthorized);
    };
  }, [load]);

  // The background logos are shown on, across the app: the one they're picked for.
  useEffect(() => {
    document.documentElement.dataset.logos = status?.logo_background ?? "dark";
  }, [status]);

  if (!status) return <div className="center muted">{error ? `Cannot reach the server: ${error}` : "Loading…"}</div>;
  if (status.auth_enabled && !status.authenticated) return <Login onDone={load} />;
  if (!status.setup_complete) return <Setup onDone={load} />;

  const logout = async () => {
    await api.post("/api/auth/logout");
    load();
  };

  return (
    <ActivityProvider>
    <div className="shell">
      <nav className="sidebar">
        <div className="brand">
          <Logo /> EPG Alligator
        </div>
        {NAV.filter((n) => (n.to !== "/tmdb" || status.tmdb_enabled) && (n.to !== "/espn" || status.espn_enabled)).map((n) => (
          <NavLink key={n.to} to={n.to} end={n.to === "/"} className="nav-link">
            {n.label}
            {n.to === "/sources" && <SourcesDown />}
          </NavLink>
        ))}
        <div className="sidebar-foot">
          <ActivityIndicator />
          {status.auth_enabled && (
            <button className="link-btn" onClick={logout}>
              Log out
            </button>
          )}
          {/* "v0.1.0" for a release; a branch's build says "dev · abc1234" */}
          <span className="muted small">{/^\d/.test(status.version) ? `v${status.version}` : status.version}</span>
        </div>
      </nav>
      <main className="content">
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/guide" element={<Guide />} />
          <Route path="/channels" element={<Channels />} />
          <Route path="/formats" element={<Formats />} />
          <Route path="/rules" element={<Rules />} />
          <Route path="/sources" element={<Sources />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="/tmdb" element={<Tmdb />} />
          <Route path="/espn" element={<Espn />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
    </ActivityProvider>
  );
}
