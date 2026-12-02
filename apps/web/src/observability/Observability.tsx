import { Background, BackgroundVariant, Handle, Position, ReactFlow, ReactFlowProvider } from "@xyflow/react";
import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { CATEGORY_COLORS, toFlow, type ArchNode } from "../architecture/graph";
import { PALETTE, TimeChart, fmt } from "../components/Charts";
import { IconArrowRight } from "../components/Icons";
import { Card, Empty, Spinner, Stat, ms, num, pct } from "../components/ui";
import { useResults, useSimulations, useTypes } from "../hooks/queries";
import { api } from "../services/api";
import { failureWindows } from "../simulation/Results";

const METRIC_INFO: Record<string, string> = {
  util: "Utilisation", queue: "Queue depth", rps: "Arrivals /s", done_rps: "Completions /s", err_rps: "Errors /s",
  latency_ms: "Mean latency (ms)", queue_wait_ms: "Mean queue wait (ms)", replicas: "Replicas", hit_ratio: "Cache hit ratio",
  consumer_lag: "Kafka consumer lag", kv_cache_util: "KV-cache utilisation", vram_util: "VRAM utilisation", gpu_busy: "GPU busy",
  tokens_per_s: "Tokens /s", active_sequences: "Active sequences", inference_queue: "Inference queue", ttft_ms: "TTFT (ms)",
  connections_in_use: "DB connections in use", up: "Up (1/0)", healthy_backends: "Healthy backends",
};

type MiniData = ArchNode["data"] & { value?: number; metric?: string; hl?: boolean; max?: number };

function MiniNode({ data }: { data: any }) {
  const d = data as MiniData;
  const color = CATEGORY_COLORS[d.meta?.category ?? "traditional"];
  const share = d.max ? (d.value ?? 0) / d.max : 0;
  return (
    <div className={`mini ${d.hl ? "hl" : ""}`} style={{ ["--cat" as any]: color, ["--heat" as any]: share }}>
      <Handle type="target" position={Position.Left} />
      <Handle type="source" position={Position.Right} />
      <div className="mini-n">{d.c.name || d.c.id}</div>
      {d.value !== undefined && <div className="mini-v">{fmt(d.value, 2)}</div>}
    </div>
  );
}
const miniTypes: any = { arch: MiniNode, group: MiniNode };

export default function Observability() {
  const { pid, sid } = useParams();
  const nav = useNavigate();
  const types = useTypes();
  const { data: sims } = useSimulations(pid);
  const completed = (sims ?? []).filter((s) => s.status === "completed");
  const runId = sid ?? completed[0]?.id;
  const { data: r } = useResults(runId);
  const sim = completed.find((s) => s.id === runId);
  const { data: version } = useQuery({
    queryKey: ["version", sim?.architecture_version_id],
    enabled: !!sim?.architecture_id,
    queryFn: () => api.version(sim!.architecture_id!, sim!.architecture_version_id),
  });
  const [metric, setMetric] = useState("util");
  const [hl, setHl] = useState<string | null>(null);

  const metrics = useMemo(() => {
    const s = new Set<string>();
    for (const c of Object.values(r?.timeseries.components ?? {})) Object.keys(c).forEach((k) => s.add(k));
    return [...s];
  }, [r]);

  const series = useMemo(
    () =>
      Object.entries(r?.timeseries.components ?? {})
        .filter(([, c]) => c[metric]?.some((v) => v !== 0))
        .map(([cid, c], i) => ({
          key: cid,
          name: r!.components[cid]?.name ?? cid,
          values: c[metric],
          color: PALETTE[i % PALETTE.length],
        })),
    [r, metric],
  );

  const flow = useMemo(() => {
    if (!version?.graph || !r) return null;
    const { nodes, edges } = toFlow(version.graph, types);
    const avg = (cid: string) => {
      const v = r.timeseries.components[cid]?.[metric];
      return v?.length ? v.reduce((a, b) => a + b, 0) / v.length : undefined;
    };
    const vals = nodes.map((n) => avg(n.id) ?? 0);
    const max = Math.max(1e-9, ...vals);
    return {
      nodes: nodes.map((n) => ({
        ...n,
        type: "arch",
        draggable: false,
        data: { ...n.data, value: avg(n.id), max, hl: hl === n.id },
      })),
      edges: edges.map((e) => ({ ...e, label: undefined })),
    };
  }, [version, r, metric, hl, types]);

  if (!sims) return <div className="page"><Spinner /></div>;
  if (!runId) {
    return (
      <div className="page">
        <header className="page-h">
          <div>
            <h1 className="page-title">Observability</h1>
            <p className="page-sub">Inspect per-component telemetry linked directly to your architecture topology.</p>
          </div>
        </header>
        <Card><Empty>Run a simulation in Studio to explore time-series metrics and topology heat maps.</Empty></Card>
      </div>
    );
  }
  if (!r) return <div className="page"><Spinner /></div>;

  const g = r.timeseries.global;
  const fails = failureWindows(r);
  const sel = hl ? r.components[hl] : null;

  return (
    <div className="page">
      <header className="page-h">
        <div>
          <h1 className="page-title">Observability</h1>
          <p className="page-sub">Windowed time-series telemetry linked to a thermal topology view.</p>
        </div>
        <select
          className="header-select"
          value={runId}
          aria-label="Select simulation run"
          onChange={(e) => nav(`/p/${pid}/observability/${e.target.value}`)}
        >
          {completed.map((s) => (
            <option key={s.id} value={s.id}>{s.name || s.id.slice(0, 8)} · v{s.version_number}</option>
          ))}
        </select>
      </header>

      <div className="stats">
        <Stat label="Requests" value={num(r.summary.requests, 0)} />
        <Stat label="Throughput" value={`${num(r.summary.throughput_rps)}/s`} />
        <Stat label="Median (p50)" value={ms(r.summary.latency_ms.p50)} sub={`p95 ${ms(r.summary.latency_ms.p95)}`} />
        <Stat label="p99 latency" value={ms(r.summary.latency_ms.p99)} tone={r.summary.latency_ms.p99 > 1000 ? "bad" : undefined} />
        <Stat label="Error rate" value={pct(r.summary.error_rate, 2)} tone={r.summary.error_rate > 0.01 ? "bad" : "good"} />
        {r.summary.counters.output_tokens ? <Stat label="Output tokens" value={num(r.summary.counters.output_tokens, 0)} /> : null}
        {r.summary.async_latency_ms.count ? <Stat label="Async p99" value={ms(r.summary.async_latency_ms.p99)} /> : null}
        {r.costs?.energy ? <Stat label="Facility power" value={`${num(r.costs.energy.facility_kw, 1)} kW`} /> : null}
      </div>

      <div className="grid2">
        <Card title="Requests per second">
          <TimeChart
            t={r.timeseries.t}
            unit="/s"
            failures={fails}
            series={[
              { key: "a", name: "Offered", values: g.arrival_rps },
              { key: "ok", name: "Completed", values: g.throughput_rps },
              { key: "e", name: "Errors", values: g.error_rps, color: "#d70015" },
            ]}
          />
        </Card>
        <Card title="Latency percentiles">
          <TimeChart
            t={r.timeseries.t}
            unit="ms"
            failures={fails}
            series={[
              { key: "p50", values: g.p50_ms },
              { key: "p95", values: g.p95_ms },
              { key: "p99", values: g.p99_ms },
            ]}
          />
        </Card>
        <Card
          title="Component metric explorer"
          subtitle="Click a chart line, legend entry, or topology node to cross-highlight."
          className="span2"
          actions={
            <select value={metric} onChange={(e) => setMetric(e.target.value)} aria-label="Metric">
              {metrics.map((m) => <option key={m} value={m}>{METRIC_INFO[m] ?? m}</option>)}
            </select>
          }
        >
          <div className="obs-split">
            <div style={{ minWidth: 0 }}>
              <TimeChart
                t={r.timeseries.t}
                series={series}
                height={320}
                highlight={hl}
                onClickSeries={(k) => setHl(hl === k ? null : k)}
                failures={fails}
              />
            </div>
            <div className="mini-canvas">
              {flow && (
                <ReactFlowProvider>
                  <ReactFlow
                    nodes={flow.nodes}
                    edges={flow.edges}
                    nodeTypes={miniTypes}
                    fitView
                    nodesConnectable={false}
                    onNodeClick={(_, n) => setHl(hl === n.id ? null : n.id)}
                    proOptions={{ hideAttribution: true }}
                  >
                    <Background variant={BackgroundVariant.Dots} gap={18} size={1} color="#d1d1d6" />
                  </ReactFlow>
                </ReactFlowProvider>
              )}
              {sel && (
                <div className="mini-info">
                  <div className="truncate">
                    <strong>{sel.name}</strong> · util {pct(sel.utilisation_avg, 0)} · queue peak {num(sel.queue_peak, 0)} · p95 wait {ms(sel.queue_wait_ms.p95)}
                  </div>
                  <Link className="accent-link" to={`/p/${pid}/studio/${sim?.architecture_id}?run=${runId}&focus=${hl}`}>
                    Studio <IconArrowRight size={12} />
                  </Link>
                </div>
              )}
            </div>
          </div>
        </Card>
      </div>
    </div>
  );
}
