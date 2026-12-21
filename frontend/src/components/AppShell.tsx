import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Database,
  Ellipsis,
  FlaskConical,
  History,
  LayoutDashboard,
  LogOut,
  MessageSquareText,
  Settings,
  TableProperties,
  TriangleAlert,
} from "lucide-react";
import { useState } from "react";
import { Navigate, NavLink, Outlet, useLocation, useMatch } from "react-router-dom";

import { api } from "../api/client";
import { useDataset } from "../hooks/useDataset";
import { useHealth, useUser } from "../hooks/useUser";
import { cx, ErrorBanner, linkButton, Modal, Spinner } from "./ui";

export const railLink = ({ isActive }: { isActive: boolean }) =>
  cx(
    "flex min-h-10 items-center gap-3 rounded-[0.45rem] px-3 transition-colors",
    "focus-visible:outline-[#7fd1b5]",
    isActive ? "bg-white/12 font-medium text-white" : "text-rail-text hover:bg-white/6 hover:text-white",
  );

function SystemStatus() {
  const { data, isError } = useHealth();
  const state = isError
    ? { dot: "bg-[#e06a55]", text: "Server unreachable", hint: "Check that the backend is running." }
    : !data
      ? { dot: "bg-rail-text", text: "Checking…", hint: "" }
      : data.ollama !== "ok"
        ? {
            dot: "bg-[#e8a33d]",
            text: "AI model offline",
            hint: "Start Ollama to ask questions. Everything else still works.",
          }
        : !data.model.present
          ? { dot: "bg-[#e8a33d]", text: "Model not installed", hint: `Run: ${data.model.fix}` }
          : { dot: "bg-[#7fd1b5]", text: data.model.name, hint: "The local AI model is ready." };
  return (
    <div role="status" title={state.hint} className="flex min-w-0 items-center gap-2 text-sm text-rail-text">
      <span className={cx("size-2 shrink-0 rounded-full", state.dot)} aria-hidden />
      <span className="truncate">{state.text}</span>
    </div>
  );
}

const TABS = ["Ask", "Anomalies", "Dashboard"]; // the others are under "More" on a phone
const PAGES = [
  { to: "", label: "Overview", icon: TableProperties },
  { to: "/ask", label: "Ask", icon: MessageSquareText },
  { to: "/anomalies", label: "Anomalies", icon: TriangleAlert },
  { to: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { to: "/history", label: "History", icon: History },
];

/** Pages of the open dataset: in the sidebar on a desktop, as a tab bar at the bottom of a phone. */
function DatasetNav({ id, place }: { id: number; place: "side" | "bottom" }) {
  const dataset = useDataset(id).data;
  const [more, setMore] = useState(false);
  const { pathname } = useLocation();
  if (dataset?.status !== "READY") return null;
  if (place === "side")
    return (
      <nav aria-label={dataset.name} className="mt-2 hidden flex-col gap-1 border-t border-white/15 pt-4 lg:flex">
        <p className="truncate px-3 pb-1 text-sm text-rail-text" title={dataset.name}>
          {dataset.name}
        </p>
        {PAGES.map(({ to, label, icon: Icon }) => (
          <NavLink key={label} to={`/datasets/${id}${to}`} end={to === ""} className={railLink}>
            <Icon size={18} aria-hidden /> {label}
          </NavLink>
        ))}
      </nav>
    );
  const rest = PAGES.filter((p) => !TABS.includes(p.label));
  const tab = (active: boolean) =>
    cx(
      "flex min-h-15 flex-col items-center justify-center gap-0.5 text-xs font-medium",
      active ? "text-brand" : "text-muted",
    );
  return (
    <nav
      aria-label={dataset.name}
      className="fixed inset-x-0 bottom-0 z-20 grid auto-cols-fr grid-flow-col border-t border-line bg-panel pb-[env(safe-area-inset-bottom)] lg:hidden"
    >
      {PAGES.filter((p) => TABS.includes(p.label)).map(({ to, label, icon: Icon }) => (
        <NavLink key={label} to={`/datasets/${id}${to}`} className={({ isActive }) => tab(isActive)}>
          <Icon size={20} aria-hidden /> {label}
        </NavLink>
      ))}
      <button
        type="button"
        aria-haspopup="dialog"
        onClick={() => setMore(true)}
        className={tab(rest.some((p) => pathname === `/datasets/${id}${p.to}`))}
      >
        <Ellipsis size={20} aria-hidden /> More
      </button>
      {more && (
        <Modal title={dataset.name} onClose={() => setMore(false)}>
          <div className="grid gap-2">
            {rest.map(({ to, label, icon: Icon }) => (
              <NavLink
                key={label}
                end
                to={`/datasets/${id}${to}`}
                onClick={() => setMore(false)}
                className={linkButton()}
              >
                <Icon size={18} aria-hidden /> {label}
              </NavLink>
            ))}
          </div>
        </Modal>
      )}
    </nav>
  );
}

export function AppShell() {
  const user = useUser();
  const location = useLocation();
  const open = Number(useMatch("/datasets/:id/*")?.params.id) || null;
  const client = useQueryClient();
  const logout = useMutation({
    mutationFn: () => api.post("/auth/logout"),
    onSuccess: () => {
      client.clear();
      client.setQueryData(["me"], null);
    },
  });
  if (user.isPending) return <Spinner />;
  if (!user.data) return <Navigate to="/login" replace state={{ from: location.pathname }} />;

  return (
    <div className="min-h-dvh lg:grid lg:grid-cols-[15rem_minmax(0,1fr)]">
      <aside className="sticky top-0 z-20 flex items-center gap-3 bg-rail px-4 py-2 text-white lg:h-dvh lg:flex-col lg:items-stretch lg:gap-6 lg:overflow-y-auto lg:p-4">
        <NavLink to="/datasets" className="flex items-center gap-2.5 font-semibold lg:px-2 lg:py-1">
          <img src="/icon.svg" alt="" className="size-7" />
          <span className="max-sm:sr-only">DataSense AI</span>
        </NavLink>
        <nav aria-label="Main" className="flex flex-1 gap-1 lg:flex-col">
          <NavLink to="/datasets" end={open !== null} className={railLink}>
            <Database size={18} aria-hidden /> Datasets
          </NavLink>
          {user.data.role === "admin" && (
            <NavLink to="/evaluation" className={railLink}>
              <FlaskConical size={18} aria-hidden /> <span className="max-sm:sr-only">Evaluation</span>
            </NavLink>
          )}
          <NavLink to="/settings" className={railLink}>
            <Settings size={18} aria-hidden /> <span className="max-sm:sr-only">Settings</span>
          </NavLink>
          {open && <DatasetNav id={open} place="side" />}
        </nav>
        <div className="flex min-w-0 items-center gap-3 lg:flex-col lg:items-stretch lg:border-t lg:border-white/15 lg:pt-4">
          <div className="min-w-0 max-md:[&_span:last-child]:sr-only lg:px-2">
            <SystemStatus />
          </div>
          <div className="flex items-center justify-between gap-2 lg:pl-2">
            <span className="truncate max-sm:hidden">{user.data.display_name}</span>
            <button
              type="button"
              onClick={() => logout.mutate()}
              aria-label="Sign out"
              title="Sign out"
              className="grid size-10 place-items-center rounded-[0.45rem] text-rail-text focus-visible:outline-[#7fd1b5] hover:bg-white/10 hover:text-white"
            >
              <LogOut size={18} />
            </button>
          </div>
        </div>
      </aside>
      <main className={cx("mx-auto w-full max-w-[90rem] min-w-0 px-4 py-6 md:px-8", open !== null && "max-lg:pb-24")}>
        <ErrorBanner error={logout.error} />
        <Outlet />
      </main>
      {open && <DatasetNav id={open} place="bottom" />}
    </div>
  );
}
