import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { TimeChart } from "../components/Charts";
import {
  IconArrowRight, IconChevronDown, IconChevronUp, IconPause, IconPlay, IconPlus, IconStop, IconX,
} from "../components/Icons";
import { DistField } from "../components/SchemaForm";
import { Badge, ms } from "../components/ui";
import { api } from "../services/api";
import { useSim } from "../stores/sim";
import { useStudio } from "../stores/studio";

const PATTERNS = ["constant", "ramp", "step", "spike", "periodic", "random", "flash_crowd", "custom"];
const FAILURE_KINDS = ["crash", "degrade", "capacity_loss", "partition", "region_failure"];

export function useSimConfig() {
  const meta = useStudio((s) => s.graphMeta);
  const cfg = meta.metadata?.simulation ?? {};
  const set = (patch: any) =>
    useStudio.setState((s) => ({
      graphMeta: {
        ...s.graphMeta,
        metadata: {
          ...(s.graphMeta.metadata ?? {}),
          simulation: { ...(s.graphMeta.metadata?.simulation ?? {}), ...patch },
        },
      },
      dirty: true,
    }));
  return [cfg, set] as const;
}

function Num({
  label, value, onChange, step = "any", title,
}: {
  label: string; value: any; onChange: (v: number) => void; step?: string; title?: string;
}) {
  return (
    <label className="field inline" title={title}>
      <span>{label}</span>
      <input type="number" step={step} value={value ?? ""} onChange={(e) => onChange(+e.target.value)} />
    </label>
  );
}

function WorkloadEditor() {
  const [cfg, set] = useSimConfig();
  const nodes = useStudio((s) => s.nodes);
  const clients = nodes.filter((n) => n.data.c.type === "client");
  const workloads: any[] = cfg.workloads ?? [];
  const [preview, setPreview] = useState<{ t: number[]; series: any[] } | null>(null);
  const duration = cfg.duration_s ?? 60;
  const update = (i: number, patch: any) => set({ workloads: workloads.map((w, k) => (k === i ? { ...w, ...patch } : w)) });
  const updPattern = (i: number, patch: any) => update(i, { pattern: { ...(workloads[i].pattern ?? {}), ...patch } });
  const add = () =>
    set({
      workloads: [
        ...workloads,
        { id: `wl-${workloads.length + 1}`, entry_node: clients[0]?.id, pattern: { type: "constant", rps: 100 }, read_ratio: 0.8 },
      ],
    });
  const key = JSON.stringify(workloads) + duration;

  useEffect(() => {
    if (!workloads.length) { setPreview(null); return; }
    const h = setTimeout(async () => {
      try {
        const res = await Promise.all(workloads.map((w) => api.workloadPreview(w, duration)));
        setPreview({ t: res[0].t, series: res.map((r, i) => ({ key: workloads[i].id, values: r.rps })) });
      } catch { /* invalid while typing */ }
    }, 300);
    return () => clearTimeout(h);
  }, [key]);

  return (
    <div className="wl">
      <div className="wl-list">
        {!workloads.length && (
          <div className="row gap wrap muted small">
            <span>Using each Client node's own <code>rps</code> and pattern.</span>
            <button type="button" className="btn tiny" onClick={add}><IconPlus size={12} /> Add custom workload</button>
          </div>
        )}
        {workloads.map((w, i) => (
          <div key={i} className="wl-item">
            <div className="row gap wrap">
              <input className="w-id" value={w.id} onChange={(e) => update(i, { id: e.target.value })} />
              <select value={w.entry_node ?? ""} onChange={(e) => update(i, { entry_node: e.target.value || null })}>
                <option value="">All clients</option>
                {clients.map((c) => <option key={c.id} value={c.id}>{c.data.c.name || c.id}</option>)}
              </select>
              <select value={w.mode ?? "open"} onChange={(e) => update(i, { mode: e.target.value })}>
                <option value="open">Open loop (rate)</option>
                <option value="closed">Closed loop (users)</option>
              </select>
              <button
                type="button"
                className="icon-btn danger"
                style={{ marginLeft: "auto" }}
                title="Remove workload"
                onClick={() => set({ workloads: workloads.filter((_, k) => k !== i) })}
              >
                <IconX size={14} />
              </button>
            </div>
            {(w.mode ?? "open") === "open" ? (
              <div className="row gap wrap mt-xs">
                <label className="field inline">
                  <span>Pattern</span>
                  <select value={w.pattern?.type ?? "constant"} onChange={(e) => updPattern(i, { type: e.target.value })}>
                    {PATTERNS.map((p) => <option key={p}>{p}</option>)}
                  </select>
                </label>
                <Num label="RPS" value={w.pattern?.rps} onChange={(v) => updPattern(i, { rps: v })} />
                {["ramp", "step", "spike", "periodic", "flash_crowd"].includes(w.pattern?.type) && (
                  <Num label="Peak RPS" value={w.pattern?.peak_rps} onChange={(v) => updPattern(i, { peak_rps: v })} />
                )}
                {["ramp", "step", "spike", "periodic", "flash_crowd"].includes(w.pattern?.type) && (
                  <Num label="Start (s)" value={w.pattern?.start_s ?? 0} onChange={(v) => updPattern(i, { start_s: v })} />
                )}
                {["ramp", "step", "spike", "periodic", "flash_crowd"].includes(w.pattern?.type) && (
                  <Num
                    label={w.pattern?.type === "periodic" ? "Period (s)" : "Duration (s)"}
                    value={w.pattern?.duration_s}
                    onChange={(v) => updPattern(i, { duration_s: v || null })}
                  />
                )}
                {w.pattern?.type === "step" && (
                  <Num label="Steps" step="1" value={w.pattern?.steps ?? 5} onChange={(v) => updPattern(i, { steps: v })} />
                )}
                {w.pattern?.type === "random" && (
                  <Num label="Noise" value={w.pattern?.noise ?? 0.2} onChange={(v) => updPattern(i, { noise: v })} />
                )}
                <label className="field inline">
                  <span>Arrival</span>
                  <select value={w.arrival ?? "poisson"} onChange={(e) => update(i, { arrival: e.target.value })}>
                    <option value="poisson">poisson</option>
                    <option value="deterministic">deterministic</option>
                  </select>
                </label>
              </div>
            ) : (
              <div className="row gap wrap mt-xs">
                <Num label="Users" step="1" value={w.concurrent_users ?? 100} onChange={(v) => update(i, { concurrent_users: v })} />
                <label className="field inline">
                  <span>Think time (ms)</span>
                  <DistField value={w.think_time_ms ?? { type: "exponential", mean: 1000 }} onChange={(v) => update(i, { think_time_ms: v })} />
                </label>
              </div>
            )}
            {w.pattern?.type === "custom" && (
              <label className="field mt-xs">
                <span>Points (t,rps; …)</span>
                <input
                  value={(w.pattern?.points ?? []).map((p: number[]) => p.join(",")).join("; ")}
                  onChange={(e) =>
                    updPattern(i, {
                      points: e.target.value
                        .split(";")
                        .map((s) => s.split(",").map(Number))
                        .filter((p) => p.length === 2 && p.every((x) => !Number.isNaN(x))),
                    })
                  }
                />
              </label>
            )}
            <div className="row gap wrap mt-xs">
              <Num label="Read ratio" value={w.read_ratio ?? 0.8} onChange={(v) => update(i, { read_ratio: v })} />
              <label className="field inline">
                <span>Request KB</span>
                <DistField value={w.request_size_kb ?? { type: "constant", mean: 2 }} onChange={(v) => update(i, { request_size_kb: v })} />
              </label>
              <label className="field inline">
                <span>Input tokens</span>
                <DistField value={w.ai?.input_tokens ?? { type: "lognormal", mean: 1500, cv: 0.6 }} onChange={(v) => update(i, { ai: { ...(w.ai ?? {}), input_tokens: v } })} />
              </label>
              <label className="field inline">
                <span>Output tokens</span>
                <DistField value={w.ai?.output_tokens ?? { type: "lognormal", mean: 300, cv: 0.5 }} onChange={(v) => update(i, { ai: { ...(w.ai ?? {}), output_tokens: v } })} />
              </label>
            </div>
          </div>
        ))}
        {!!workloads.length && (
          <button type="button" className="btn tiny" onClick={add}><IconPlus size={12} /> Add workload source</button>
        )}
      </div>
      <div className="wl-preview">
        {preview && <TimeChart t={preview.t} series={preview.series} height={165} unit="/s" />}
      </div>
    </div>
  );
}

function SettingsEditor() {
  const [cfg, set] = useSimConfig();
  const nodes = useStudio((s) => s.nodes);
  const failures: any[] = cfg.failures ?? [];
  const upd = (i: number, patch: any) => set({ failures: failures.map((f, k) => (k === i ? { ...f, ...patch } : f)) });

  return (
    <div className="settings-grid">
      <div>
        <h5>Simulation parameters</h5>
        <Num label="Duration (s)" value={cfg.duration_s ?? 60} onChange={(v) => set({ duration_s: v })} />
        <Num label="Warm-up (s)" value={cfg.warmup_s ?? 5} onChange={(v) => set({ warmup_s: v })} />
        <Num label="Seed" step="1" value={cfg.seed ?? 42} onChange={(v) => set({ seed: v })} />
        <Num label="Metrics window (s)" value={cfg.metrics_window_s ?? 1} onChange={(v) => set({ metrics_window_s: v })} />
        <Num label="Trace sample rate" value={cfg.trace_sample_rate ?? 0.01} onChange={(v) => set({ trace_sample_rate: v })} />
        <label className="field inline">
          <span>Random failures (MTBF)</span>
          <input type="checkbox" checked={!!cfg.random_failures} onChange={(e) => set({ random_failures: e.target.checked })} />
        </label>
      </div>
      <div>
        <h5>Scheduled failure injection</h5>
        {!failures.length && <p className="muted small mb-xs">No scheduled failures configured.</p>}
        {failures.map((f, i) => (
          <div key={i} className="row gap wrap fail-row">
            <select value={f.kind} onChange={(e) => upd(i, { kind: e.target.value })}>
              {FAILURE_KINDS.map((k) => <option key={k}>{k}</option>)}
            </select>
            {f.kind === "region_failure" ? (
              <input placeholder="Region" value={f.region ?? ""} onChange={(e) => upd(i, { region: e.target.value })} />
            ) : (
              <select value={f.target ?? ""} onChange={(e) => upd(i, { target: e.target.value })}>
                <option value="">Target…</option>
                {nodes.filter((n) => n.data.meta?.request_path).map((n) => (
                  <option key={n.id} value={n.id}>{n.data.c.name || n.id}</option>
                ))}
                {f.kind === "partition" &&
                  useStudio.getState().edges.map((e) => <option key={e.id} value={e.id}>edge {e.id}</option>)}
              </select>
            )}
            <Num label="At (s)" value={f.at_s ?? 0} onChange={(v) => upd(i, { at_s: v })} />
            <Num label="For (s)" value={f.duration_s ?? 30} onChange={(v) => upd(i, { duration_s: v })} />
            {f.kind === "degrade" && (
              <Num label="Latency ×" value={f.latency_multiplier ?? 5} onChange={(v) => upd(i, { latency_multiplier: v })} />
            )}
            {f.kind === "capacity_loss" && (
              <Num label="Fraction" value={f.capacity_fraction ?? 0.5} onChange={(v) => upd(i, { capacity_fraction: v })} />
            )}
            <button
              type="button"
              className="icon-btn danger"
              title="Remove failure"
              onClick={() => set({ failures: failures.filter((_, k) => k !== i) })}
            >
              <IconX size={14} />
            </button>
          </div>
        ))}
        <button
          type="button"
          className="btn tiny mt-xs"
          onClick={() =>
            set({
              failures: [
                ...failures,
                { kind: "crash", target: "", at_s: Math.round((cfg.duration_s ?? 60) / 3), duration_s: Math.round((cfg.duration_s ?? 60) / 3) },
              ],
            })
          }
        >
          <IconPlus size={12} /> Add failure
        </button>
      </div>
    </div>
  );
}

function Logs() {
  const log = useSim((s) => s.log);
  return (
    <div className="logs">
      {!log.length && <div className="muted small">Simulation events will appear here during execution.</div>}
      {[...log].reverse().map((l, i) => (
        <div key={i} className={`log ${l.type.includes("fail") || l.type === "error" ? "bad" : l.type.includes("overload") ? "warn" : ""}`}>
          <span className="muted mono">{l.t.toFixed(1)}s</span> {l.text}
        </div>
      ))}
    </div>
  );
}

function Problems() {
  const { issues, review, select } = useStudio();
  if (!issues.length && !review.length) {
    return <div className="muted small">Run Validate from the toolbar to inspect architectural issues and recommendations.</div>;
  }
  return (
    <div className="logs">
      {issues.map((i, k) => (
        <div
          key={k}
          className={`log click ${i.severity === "error" ? "bad" : "warn"}`}
          onClick={() => i.node_id && select(i.node_id)}
        >
          <Badge tone={i.severity === "error" ? "bad" : "warn"}>{i.severity}</Badge> {i.message}
        </div>
      ))}
      {review
        .filter((r) => r.kind !== "error" && r.kind !== "warning")
        .map((r, k) => (
          <div key={`r${k}`} className="log click" onClick={() => r.node_id && select(r.node_id)}>
            <Badge tone={r.severity === "high" ? "bad" : r.severity === "medium" ? "warn" : ""}>
              {r.kind.replace(/_/g, " ")}
            </Badge>{" "}
            {r.observed}
            {r.suggested_change && <span className="muted"> → {r.suggested_change}</span>}
          </div>
        ))}
    </div>
  );
}

function LiveRun({ onStart }: { onStart: (opts: any) => void }) {
  const { pid } = useParams();
  const sim = useSim();
  const [mode, setMode] = useState("simulated");
  const [approved, setApproved] = useState(false);
  const [reps, setReps] = useState(1);
  const running = ["running", "queued", "paused"].includes(sim.status);
  const hasReal = useStudio((s) => s.nodes.some((n) => n.data.c.execution_mode && n.data.c.execution_mode !== "simulated"));
  const last = sim.series.t.length - 1;

  return (
    <div className="live">
      <div className="live-ctl">
        <div className="row gap wrap">
          {!running ? (
            <button
              type="button"
              className="btn primary"
              onClick={() => onStart({ execution_mode: mode, approved_real_execution: approved, replications: reps })}
              disabled={mode !== "simulated" && !approved}
            >
              <IconPlay size={13} /> Run simulation
            </button>
          ) : (
            <>
              {sim.status === "paused" ? (
                <button type="button" className="btn" onClick={() => api.resume(sim.runId!)}>
                  <IconPlay size={13} /> Resume
                </button>
              ) : (
                <button type="button" className="btn" onClick={() => api.pause(sim.runId!)}>
                  <IconPause size={13} /> Pause
                </button>
              )}
              <button type="button" className="btn danger" onClick={() => api.cancel(sim.runId!)}>
                <IconStop size={13} /> Stop
              </button>
            </>
          )}
          <label className="field inline">
            <span>Mode</span>
            <select value={mode} onChange={(e) => setMode(e.target.value)}>
              <option value="simulated">Simulated</option>
              <option value="hybrid" disabled={!hasReal}>Hybrid</option>
            </select>
          </label>
          <Num label="Runs" step="1" value={reps} onChange={(v) => setReps(Math.max(1, Math.min(20, v)))} />
        </div>

        {mode !== "simulated" && (
          <label className="approve">
            <input type="checkbox" checked={approved} onChange={(e) => setApproved(e.target.checked)} />
            <span>I approve calling the real components configured in this architecture (resource- and time-limited).</span>
          </label>
        )}

        <div className="progress"><div style={{ width: `${sim.progress * 100}%` }} /></div>

        <div className="row gap wrap small">
          <Badge dot tone={sim.status === "completed" ? "good" : sim.status === "failed" ? "bad" : running ? "info" : ""}>
            {sim.status}
          </Badge>
          {sim.stage && running && <span className="muted">{sim.stage}</span>}
          {last >= 0 && (
            <span className="live-nums">
              <span>t={sim.t.toFixed(0)}s</span>
              <span>{sim.series.throughput[last].toFixed(0)} req/s</span>
              <span>p99 {ms(sim.series.p99[last])}</span>
              {sim.series.errors[last] > 0 && <span className="bad">{sim.series.errors[last].toFixed(1)} err/s</span>}
            </span>
          )}
          {sim.status === "completed" && sim.runId && (
            <Link className="btn tiny primary" to={`/p/${pid}/runs/${sim.runId}`}>
              Results <IconArrowRight size={12} />
            </Link>
          )}
        </div>
      </div>

      <div className="live-charts">
        <TimeChart
          t={sim.series.t}
          height={148}
          unit="/s"
          series={[
            { key: "arrival", values: sim.series.arrival, name: "Offered" },
            { key: "throughput", values: sim.series.throughput, name: "Completed" },
            { key: "errors", values: sim.series.errors, name: "Errors", color: "#d70015" },
          ]}
        />
        <TimeChart
          t={sim.series.t}
          height={148}
          unit="ms"
          series={[
            { key: "p50", values: sim.series.p50 },
            { key: "p95", values: sim.series.p95 },
            { key: "p99", values: sim.series.p99 },
          ]}
        />
      </div>
    </div>
  );
}

export default function BottomPanel({
  onStart, tab, setTab, collapsed, onToggle,
}: {
  onStart: (o: any) => void;
  tab: string;
  setTab: (t: string) => void;
  collapsed: boolean;
  onToggle: () => void;
}) {
  const issues = useStudio((s) => s.issues);
  const sim = useSim();
  const tabs = useMemo(
    () => ["Run", "Workload", "Settings & failures", "Logs", `Problems${issues.length ? ` (${issues.length})` : ""}`],
    [issues.length],
  );

  return (
    <div className={`bottom ${collapsed ? "collapsed" : ""}`}>
      <div className="bottom-bar">
        <div className="tabs">
          {tabs.map((t) => {
            const base = t.split(" (")[0];
            return (
              <button
                key={t}
                type="button"
                className={tab === base && !collapsed ? "on" : ""}
                onClick={() => {
                  setTab(base);
                  if (collapsed) onToggle();
                }}
              >
                {t}
              </button>
            );
          })}
        </div>
        <div className="row gap-xs" style={{ paddingRight: 10 }}>
          {collapsed && sim.status !== "idle" && (
            <Badge dot tone={sim.status === "completed" ? "good" : sim.status === "failed" ? "bad" : "info"}>
              {sim.status}
            </Badge>
          )}
          <button
            type="button"
            className="icon-btn"
            onClick={onToggle}
            title={collapsed ? "Expand console" : "Collapse console"}
          >
            {collapsed ? <IconChevronUp size={15} /> : <IconChevronDown size={15} />}
          </button>
        </div>
      </div>

      {!collapsed && (
        <div className="bottom-body">
          {tab === "Run" && <LiveRun onStart={onStart} />}
          {tab === "Workload" && <WorkloadEditor />}
          {tab === "Settings & failures" && <SettingsEditor />}
          {tab === "Logs" && <Logs />}
          {tab === "Problems" && <Problems />}
        </div>
      )}
    </div>
  );
}
