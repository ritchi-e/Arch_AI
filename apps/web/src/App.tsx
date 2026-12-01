import { useEffect } from "react";
import { NavLink, Navigate, Outlet, Route, Routes, useParams } from "react-router-dom";
import AIInfrastructure from "./ai/AIInfrastructure";
import Studio from "./architecture/Studio";
import Assistant from "./assistant/Assistant";
import Challenges from "./challenges/Challenges";
import Economics from "./economics/Economics";
import { useProject } from "./hooks/queries";
import Observability from "./observability/Observability";
import Dashboard from "./pages/Dashboard";
import Login from "./pages/Login";
import Settings from "./pages/Settings";
import { api } from "./services/api";
import Results, { Compare } from "./simulation/Results";
import SimulationLab from "./simulation/SimulationLab";
import { useAuth } from "./stores/auth";

const NAV = [
  ["studio", "Architecture Studio", "◇"],
  ["lab", "Simulation Lab", "▶"],
  ["ai", "AI Infrastructure", "✦"],
  ["economics", "Economics", "$"],
  ["observability", "Observability", "∿"],
  ["challenges", "Challenges", "⚑"],
  ["assistant", "AI Assistant", "✧"],
  ["settings", "Settings", "⚙"],
];

function Shell() {
  const { pid } = useParams();
  const { data: project } = useProject(pid);
  const { user, setUser, logout } = useAuth();
  useEffect(() => { if (!user) api.me().then(setUser).catch(() => {}); }, []);
  return (
    <div className="shell">
      <nav className="sidenav">
        <NavLink to="/" className="brand"><span className="logo">◭</span> ArchSim AI</NavLink>
        <NavLink to="/" end className="nav"><span className="ni">⌂</span>Dashboard</NavLink>
        {pid && <div className="nav-project" title={project?.name}>{project?.name ?? "…"}</div>}
        {pid && NAV.map(([k, label, icon]) => <NavLink key={k} to={`/p/${pid}/${k}`} className="nav"><span className="ni">{icon}</span>{label}</NavLink>)}
        <div className="spacer" />
        <div className="nav-user">{user?.email}<button className="btn ghost tiny" onClick={() => { logout(); location.href = "/login"; }}>Sign out</button></div>
      </nav>
      <main className="content"><Outlet /></main>
    </div>
  );
}

function RequireAuth({ children }: { children: JSX.Element }) {
  const token = useAuth((s) => s.token);
  return token ? children : <Navigate to="/login" replace />;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route element={<RequireAuth><Shell /></RequireAuth>}>
        <Route path="/" element={<Dashboard />} />
        <Route path="/p/:pid" element={<Navigate to="studio" replace />} />
        <Route path="/p/:pid/studio" element={<Studio />} />
        <Route path="/p/:pid/studio/:aid" element={<Studio />} />
        <Route path="/p/:pid/lab" element={<SimulationLab />} />
        <Route path="/p/:pid/runs/:sid" element={<Results />} />
        <Route path="/p/:pid/compare" element={<Compare />} />
        <Route path="/p/:pid/ai" element={<AIInfrastructure />} />
        <Route path="/p/:pid/economics" element={<Economics />} />
        <Route path="/p/:pid/observability" element={<Observability />} />
        <Route path="/p/:pid/observability/:sid" element={<Observability />} />
        <Route path="/p/:pid/challenges" element={<Challenges />} />
        <Route path="/p/:pid/assistant" element={<Assistant />} />
        <Route path="/p/:pid/settings" element={<Settings />} />
      </Route>
      <Route path="*" element={<Navigate to="/" />} />
    </Routes>
  );
}
