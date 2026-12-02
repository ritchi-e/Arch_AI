import { useEffect, useState } from "react";
import { NavLink, Navigate, Outlet, Route, Routes, useParams } from "react-router-dom";
import AIInfrastructure from "./ai/AIInfrastructure";
import Studio from "./architecture/Studio";
import Assistant from "./assistant/Assistant";
import Challenges from "./challenges/Challenges";
import {
  BrandMark, IconActivity, IconCanvas, IconCpu, IconDollar, IconFlag,
  IconHome, IconMessage, IconPlay, IconSettings, IconSidebar, IconSignOut,
} from "./components/Icons";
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

const NAV_GROUPS = [
  {
    label: "Design & Run",
    items: [
      { key: "studio", label: "Studio", Icon: IconCanvas },
      { key: "lab", label: "Simulation Lab", Icon: IconPlay },
      { key: "observability", label: "Observability", Icon: IconActivity },
    ],
  },
  {
    label: "Planning",
    items: [
      { key: "ai", label: "GPU & Inference", Icon: IconCpu },
      { key: "economics", label: "Economics", Icon: IconDollar },
    ],
  },
  {
    label: "Practice & Analysis",
    items: [
      { key: "assistant", label: "Engineering Advisor", Icon: IconMessage },
      { key: "challenges", label: "Challenges", Icon: IconFlag },
      { key: "settings", label: "Settings", Icon: IconSettings },
    ],
  },
];

function Shell() {
  const { pid } = useParams();
  const { data: project } = useProject(pid);
  const { user, setUser, logout } = useAuth();
  const [collapsed, setCollapsed] = useState(false);

  useEffect(() => {
    if (!user) api.me().then(setUser).catch(() => {});
  }, []);

  const initials = String(user?.name || user?.email || "U")
    .split(/[\s@._-]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((s: string) => s[0]?.toUpperCase())
    .join("");

  return (
    <div className={`shell ${collapsed ? "sidebar-collapsed" : ""}`}>
      <nav className="sidenav" aria-label="Main navigation">
        <div className="sidenav-top">
          <NavLink to="/" className="brand" title="ArchSim">
            <BrandMark size={26} />
            {!collapsed && <span className="brand-name">ArchSim</span>}
          </NavLink>
          <button
            type="button"
            className="icon-btn"
            onClick={() => setCollapsed((c) => !c)}
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            <IconSidebar size={15} />
          </button>
        </div>

        <div className="sidenav-scroll">
          <NavLink to="/" end className="nav" title="Projects">
            <span className="ni"><IconHome size={16} /></span>
            {!collapsed && <span>Projects</span>}
          </NavLink>

          {pid && (
            <>
              <div className="nav-divider" />
              {!collapsed && (
                <div className="nav-project-pill" title={project?.name}>
                  <span className="nav-project-dot" />
                  <span className="nav-project-name">{project?.name ?? "Loading…"}</span>
                </div>
              )}

              {NAV_GROUPS.map((group) => (
                <div key={group.label} className="nav-group">
                  {!collapsed && <div className="nav-group-label">{group.label}</div>}
                  {group.items.map(({ key, label, Icon }) => (
                    <NavLink key={key} to={`/p/${pid}/${key}`} className="nav" title={label}>
                      <span className="ni"><Icon size={16} /></span>
                      {!collapsed && <span>{label}</span>}
                    </NavLink>
                  ))}
                </div>
              ))}
            </>
          )}
        </div>

        <div className="nav-user">
          <div className="avatar" title={user?.email}>{initials}</div>
          {!collapsed && (
            <div className="nav-user-meta">
              <div className="nav-user-name">{user?.name || user?.email?.split("@")[0] || "Account"}</div>
              <div className="nav-user-email">{user?.email}</div>
            </div>
          )}
          <button
            type="button"
            className="icon-btn"
            title="Sign out"
            aria-label="Sign out"
            onClick={() => {
              logout();
              location.href = "/login";
            }}
          >
            <IconSignOut size={15} />
          </button>
        </div>
      </nav>
      <main className="content">
        <Outlet />
      </main>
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
