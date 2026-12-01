import type { Architecture, Catalog, Project, Result, SimRun, Version, Graph, Recommendation, Costs } from "./types";

const BASE = "/api/v1";

export class ApiError extends Error {
  constructor(public status: number, public detail: any) {
    super(typeof detail === "string" ? detail : detail?.message ?? JSON.stringify(detail));
  }
}

export function getToken(): string | null {
  try { return localStorage.getItem("archsim.token"); } catch { return null; }
}
export function setToken(t: string | null) {
  try { t ? localStorage.setItem("archsim.token", t) : localStorage.removeItem("archsim.token"); } catch { /* ignore */ }
}

export async function req<T = any>(method: string, path: string, body?: any, raw = false): Promise<T> {
  const headers: Record<string, string> = {};
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const r = await fetch(BASE + path, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined });
  if (r.status === 401 && !path.startsWith("/auth")) {
    setToken(null);
    window.location.href = "/login";
  }
  if (!r.ok) {
    let detail: any = r.statusText;
    try { detail = (await r.json()).detail; } catch { /* ignore */ }
    throw new ApiError(r.status, detail);
  }
  if (r.status === 204) return undefined as T;
  return (raw ? r.text() : r.json()) as Promise<T>;
}

export const api = {
  register: (email: string, password: string, name: string) => req("POST", "/auth/register", { email, password, name }),
  login: (email: string, password: string) => req("POST", "/auth/login", { email, password }),
  me: () => req("GET", "/auth/me"),
  health: () => req("GET", "/health"),

  projects: () => req<Project[]>("GET", "/projects"),
  project: (id: string) => req<Project>("GET", `/projects/${id}`),
  createProject: (b: any) => req<Project>("POST", "/projects", b),
  patchProject: (id: string, b: any) => req<Project>("PATCH", `/projects/${id}`, b),
  deleteProject: (id: string) => req("DELETE", `/projects/${id}`),
  members: (id: string) => req<any[]>("GET", `/projects/${id}/members`),
  addMember: (id: string, email: string, role: string) => req("POST", `/projects/${id}/members`, { email, role }),

  templates: () => req<any[]>("GET", "/templates"),
  architectures: (pid: string) => req<Architecture[]>("GET", `/projects/${pid}/architectures`),
  architecture: (id: string) => req<Architecture>("GET", `/architectures/${id}`),
  createArchitecture: (pid: string, b: any) => req<Architecture>("POST", `/projects/${pid}/architectures`, b),
  saveArchitecture: (id: string, graph: Graph, label = "", name?: string) => req<Architecture>("PUT", `/architectures/${id}`, { graph, label, name }),
  deleteArchitecture: (id: string) => req("DELETE", `/architectures/${id}`),
  validateGraph: (graph: Graph) => req<any>("POST", "/architectures/validate", { graph }),
  versions: (id: string) => req<Version[]>("GET", `/architectures/${id}/versions`),
  version: (id: string, vid: string) => req<Version>("GET", `/architectures/${id}/versions/${vid}`),
  activateVersion: (id: string, vid: string) => req<Architecture>("POST", `/architectures/${id}/versions/${vid}/activate`),
  duplicate: (id: string, name?: string) => req<Architecture>("POST", `/architectures/${id}/duplicate`, { name }),

  catalog: () => req<Catalog>("GET", "/components/catalog"),
  workloadTemplates: () => req<any[]>("GET", "/workloads/templates"),
  workloadPreview: (w: any, duration: number) => req<{ t: number[]; rps: number[] }>("POST", `/workloads/preview?duration_s=${duration}`, w),

  simulations: (pid: string) => req<SimRun[]>("GET", `/projects/${pid}/simulations`),
  simulation: (id: string) => req<SimRun>("GET", `/simulations/${id}`),
  startSimulation: (b: any) => req<SimRun>("POST", "/simulations", b),
  pause: (id: string) => req("POST", `/simulations/${id}/pause`),
  resume: (id: string) => req("POST", `/simulations/${id}/resume`),
  cancel: (id: string) => req("POST", `/simulations/${id}/cancel`),
  deleteSimulation: (id: string) => req("DELETE", `/simulations/${id}`),
  results: (id: string) => req<Result>("GET", `/simulations/${id}/results`),
  recommendations: (id: string) => req<Recommendation[]>("GET", `/simulations/${id}/recommendations`),
  report: (id: string) => req<string>("GET", `/simulations/${id}/report`, undefined, true),
  compare: (a: string, b: string) => req<any>("GET", `/simulations/compare?a=${a}&b=${b}`),

  estimate: (b: any) => req<Costs>("POST", "/economics/estimate", b),
  hardware: () => req<any[]>("GET", "/economics/hardware"),
  energyPricing: () => req<any[]>("GET", "/economics/energy-pricing"),
  econCatalog: () => req<any>("GET", "/economics/catalog"),
  gpuEstimate: (b: any) => req<any>("POST", "/economics/gpu-estimate", b),
  compareGpus: (model: string, i: number, o: number, rps: number) =>
    req<any>("GET", `/economics/compare-gpus?model=${model}&input_tokens=${i}&output_tokens=${o}&target_rps=${rps}`),
  assumptionDefaults: () => req<any>("GET", "/economics/assumptions/defaults"),

  conversations: (pid: string) => req<any[]>("GET", `/assistant/conversations?project_id=${pid}`),
  conversation: (id: string) => req<any>("GET", `/assistant/conversations/${id}`),
  createConversation: (b: any) => req<any>("POST", "/assistant/conversations", b),
  sendMessage: (id: string, b: any) => req<any>("POST", `/assistant/conversations/${id}/messages`, b),
  analyse: (sid: string) => req<any>("POST", `/assistant/analyse/${sid}`),
  applyRecommendation: (rid: string) => req<any>("POST", `/assistant/recommendations/${rid}/apply`),
  runExperiment: (b: any) => req<SimRun>("POST", "/assistant/experiments/run", b),

  challenges: () => req<any[]>("GET", "/challenges"),
  challenge: (id: string) => req<any>("GET", `/challenges/${id}`),
  startChallenge: (id: string, project_id: string) => req<any>("POST", `/challenges/${id}/start`, { project_id }),
  evaluateChallenge: (id: string, simulation_id: string) => req<any>("POST", `/challenges/${id}/evaluate`, { simulation_id }),
  leaderboard: (id: string) => req<any[]>("GET", `/challenges/${id}/leaderboard`),
};

export function simSocket(id: string, onMsg: (m: any) => void): WebSocket {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws/simulations/${id}?token=${getToken() ?? ""}`);
  ws.onmessage = (e) => { try { onMsg(JSON.parse(e.data)); } catch { /* ignore */ } };
  return ws;
}

export function download(name: string, content: string, type = "application/json") {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([content], { type }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
