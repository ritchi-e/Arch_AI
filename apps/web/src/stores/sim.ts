import { create } from "zustand";

export interface LiveState {
  runId: string | null;
  status: string;
  progress: number;
  t: number;
  stage: string;
  series: { t: number[]; arrival: number[]; throughput: number[]; errors: number[]; p50: number[]; p95: number[]; p99: number[] };
  components: Record<string, Record<string, number>>;
  overloaded: Record<string, boolean>;
  failed: Record<string, boolean>;
  log: { t: number; type: string; text: string }[];
  start: (runId: string) => void;
  onMessage: (m: any) => void;
  reset: () => void;
  setComponents: (c: Record<string, Record<string, number>>) => void;
}

const empty = () => ({ t: [], arrival: [], throughput: [], errors: [], p50: [], p95: [], p99: [] });

export const useSim = create<LiveState>((set, get) => ({
  runId: null, status: "idle", progress: 0, t: 0, stage: "", series: empty(), components: {}, overloaded: {}, failed: {}, log: [],
  start: (runId) => set({ runId, status: "queued", progress: 0, series: empty(), components: {}, overloaded: {}, failed: {}, log: [], stage: "" }),
  reset: () => set({ runId: null, status: "idle", progress: 0, series: empty(), components: {}, overloaded: {}, failed: {}, log: [], stage: "" }),
  setComponents: (components) => set({ components }),
  onMessage: (m) => {
    const s = get();
    const log = (type: string, text: string, t = s.t) => ({ log: [...s.log.slice(-400), { t, type, text }] });
    switch (m.type) {
      case "simulation.started": set({ status: "running", ...log("info", "Simulation started") }); break;
      case "simulation.status": set({ stage: m.stage, ...log("info", m.stage + (m.component ? `: ${m.component}` : "")) }); break;
      case "simulation.paused": set({ status: "paused", ...log("info", "Paused") }); break;
      case "simulation.resumed": set({ status: "running", ...log("info", "Resumed") }); break;
      case "simulation.progress": {
        const g = m.global;
        const ser = s.series;
        const cap = (a: number[], v: number) => [...a.slice(-600), v];
        const failed = { ...s.failed };
        const overloaded = { ...s.overloaded };
        const newLog = [...s.log];
        for (const ev of m.events ?? []) {
          if (ev.type === "component.failed") failed[ev.component] = true;
          if (ev.type === "component.recovered") failed[ev.component] = false;
          if (ev.type === "component.overloaded") overloaded[ev.component] = true;
          if (ev.type === "component.recovered_from_overload") overloaded[ev.component] = false;
          newLog.push({ t: ev.t, type: ev.type, text: `${ev.type} ${ev.component ?? ""} ${ev.payload ? JSON.stringify(ev.payload) : ""}` });
        }
        set({
          status: "running", progress: m.progress, t: m.t, components: m.components, failed, overloaded, log: newLog.slice(-400),
          series: {
            t: cap(ser.t, m.t), arrival: cap(ser.arrival, g.arrival_rps), throughput: cap(ser.throughput, g.throughput_rps),
            errors: cap(ser.errors, g.error_rps), p50: cap(ser.p50, g.p50_ms), p95: cap(ser.p95, g.p95_ms), p99: cap(ser.p99, g.p99_ms),
          },
        });
        break;
      }
      case "simulation.completed": set({ status: "completed", progress: 1, ...log("success", "Simulation completed") }); break;
      case "simulation.cancelled": set({ status: "cancelled", ...log("warn", "Simulation cancelled") }); break;
      case "simulation.error": set({ status: "failed", ...log("error", m.message ?? "Simulation failed") }); break;
    }
  },
}));
