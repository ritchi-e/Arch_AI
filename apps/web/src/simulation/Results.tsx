import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Bars, TimeChart } from "../components/Charts";
import {
  IconActivity, IconCanvas, IconCompare, IconDownload, IconMessage, IconRefresh,
} from "../components/Icons";
import { Badge, Card, Empty, Markdown, Segmented, Spinner, Stat, TableWrap, ms, num, pct, usd } from "../components/ui";
import { useResults } from "../hooks/queries";
import { api, download } from "../services/api";
import type { Recommendation, Result } from "../services/types";

export function failureWindows(r: Result) {
  const out: { from: number; to: number; target: string }[] = [];
  const open: Record<string, number> = {};
  for (const f of r.failures ?? []) {
    if (f.type === "component.failed") open[f.target] = f.t;
    else if (open[f.target] !== undefined) {
      out.push({ from: open[f.target], to: f.t, target: f.target });
      delete open[f.target];
    }
  }
  for (const [t, from] of Object.entries(open)) out.push({ from, to: r.run.duration_s, target: t });
  return out;
}

function Waterfall({ trace }: { trace: Result["traces"][number] }) {
  const t0 = trace.start_ms, total = Math.max(1, trace.latency_ms);
  return (
    <div className="waterfall">
      {trace.spans.map((s, i) => (
        <div key={i} className="wf-row">
          <span className="wf-l" title={s.component}>{s.component}</span>
          <div className="wf-track">
            <div
              className={`wf-bar ${s.status !== "ok" ? "bad" : ""}`}
              style={{
                left: `${((s.start_ms - t0) / total) * 100}%`,
                width: `${Math.max(0.5, ((s.end_ms - s.start_ms) / total) * 100)}%`,
              }}
              title={`${ms(s.end_ms - s.start_ms)} (queue ${ms(s.queue_ms)})`}
            >
              {s.queue_ms > 0 && (
                <div
                  className="wf-q"
                  style={{ width: `${Math.min(100, (s.queue_ms / Math.max(0.001, s.end_ms - s.start_ms)) * 100)}%` }}
                />
              )}
            </div>
          </div>
          <span className="wf-v">{ms(s.end_ms - s.start_ms)}</span>
        </div>
      ))}
    </div>
  );
}

export function RecommendationCard({
  r, simId, onApplied, archId,
}: {
  r: Recommendation; simId: string; archId?: string; onApplied?: () => void;
}) {
  const { pid } = useParams();
  const nav = useNavigate();
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const rid = r.recommendation_id ?? r.id;

  const applyAndValidate = async (validate: boolean) => {
    setBusy(true);
    try {
      const out = await api.applyRecommendation(rid);
      setMsg(`Created version v${out.version_number}: ${out.changes.join("; ")}`);
      onApplied?.();
      if (validate) {
        const res = await api.results(simId);
        const cfg = res.run.config;
        const run = await api.startSimulation({
          architecture_id: out.architecture_id,
          version_id: out.version_id,
          name: `Validate: ${r.suggested_change.slice(0, 50)}`,
          config: {
            duration_s: cfg.duration_s, warmup_s: cfg.warmup_s, seed: cfg.seed,
            workloads: cfg.workloads, failures: cfg.failures, metrics_window_s: cfg.metrics_window_s,
          },
        });
        nav(`/p/${pid}/runs/${run.id}?baseline=${simId}`);
      }
    } catch (e: any) {
      setMsg(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="rec">
      <div className="row gap between wrap">
        <strong className="rec-title">{r.suggested_change}</strong>
        <Badge tone={r.confidence === "high" ? "good" : r.confidence === "medium" ? "info" : ""}>
          {r.confidence} confidence
        </Badge>
      </div>
      <div className="small"><span className="lbl obs">Observed</span> {r.problem}</div>
      <div className="small evidence">
        {Object.entries(r.evidence).slice(0, 8).map(([k, v]) => (
          <code key={k}>{k}={typeof v === "number" ? +v.toFixed(3) : String(v)}</code>
        ))}
      </div>
      <div className="small"><span className="lbl est">Estimate</span> {r.expected_effect.text}</div>
      <div className="small muted">Cost: {r.cost_implication} · Assumptions: {r.assumptions.join("; ")}</div>
      {r.status === "applied" ? (
        <div><Badge dot tone="good">Applied</Badge></div>
      ) : (
        <div className="row gap wrap mt-xs">
          <button type="button" className="btn small" disabled={busy} onClick={() => applyAndValidate(false)}>
            Apply as new version
          </button>
          <button type="button" className="btn small primary" disabled={busy} onClick={() => applyAndValidate(true)}>
            Apply & run validation
          </button>
        </div>
      )}
      {msg && (
        <div className="small muted">
          {msg} {archId && <Link to={`/p/${pid}/studio/${archId}`}>Open in Studio</Link>}
        </div>
      )}
    </div>
  );
}

export default function Results() {
  const { pid, sid } = useParams();
  const { data: sim } = useQuery({
    queryKey: ["sim", sid],
    queryFn: () => api.simulation(sid!),
    refetchInterval: (q) => (q.state.data && ["completed", "failed", "cancelled"].includes(q.state.data.status) ? false : 1500),
  });
  const done = sim?.status === "completed";
  const { data: r } = useResults(done ? sid : null);
  const { data: recs } = useQuery({ queryKey: ["recs", sid], queryFn: () => api.recommendations(sid!), enabled: done });
  const qc = useQueryClient();
  const nav = useNavigate();
  const [trace, setTrace] = useState(0);
  const [tab, setTab] = useState("Overview");
  const baseline = new URLSearchParams(location.search).get("baseline");
  const fails = useMemo(() => (r ? failureWindows(r) : []), [r]);

  if (!sim) return <div className="page"><Spinner /></div>;
  if (!done) {
    return (
      <div className="page">
        <h1 className="page-title">{sim.name || sim.id}</h1>
        <Card className="mt">
          <div className="row gap">
            <Badge dot tone={sim.status === "failed" ? "bad" : "info"}>{sim.status}</Badge>
            {sim.status === "running" && (
              <div className="progress grow"><div style={{ width: `${sim.progress * 100}%` }} /></div>
            )}
          </div>
          {sim.error && <pre className="err mt">{sim.error}</pre>}
        </Card>
      </div>
    );
  }
  if (!r) return <div className="page"><Spinner /></div>;

  const s = r.summary;
  const ts = r.timeseries;
  const comps = Object.values(r.components);
  const studio = `/p/${pid}/studio/${sim.architecture_id}`;

  return (
    <div className="page">
      <header className="page-h">
        <div style={{ minWidth: 0 }}>
          <div className="row gap wrap">
            <h1 className="page-title">{sim.name || "Simulation"}</h1>
            <Badge dot tone="good">Completed</Badge>
          </div>
          <p className="page-sub">
            {sim.architecture_name} v{sim.version_number} · seed {r.run.seed} · {r.run.duration_s}s virtual in {s.wall_clock_s.toFixed(1)}s wall
            {s.speedup ? ` (${s.speedup.toFixed(0)}× real time)` : ""} · {r.run.basis}
          </p>
        </div>
        <div className="row gap wrap">
          {baseline && (
            <Link className="btn primary small" to={`/p/${pid}/compare?a=${baseline}&b=${sid}`}>
              <IconCompare size={14} /> Compare with baseline
            </Link>
          )}
          <Link className="btn small" to={`${studio}?run=${sid}`}><IconCanvas size={14} /> Canvas</Link>
          <Link className="btn small" to={`/p/${pid}/observability/${sid}`}><IconActivity size={14} /> Observability</Link>
          <Link className="btn small" to={`/p/${pid}/assistant?sim=${sid}`}><IconMessage size={14} /> Advisor</Link>
          <button
            type="button"
            className="btn small"
            onClick={async () => download(`report-${sid!.slice(0, 8)}.md`, await api.report(sid!), "text/markdown")}
          >
            <IconDownload size={14} /> Report
          </button>
          <button
            type="button"
            className="btn small"
            onClick={() => download(`results-${sid!.slice(0, 8)}.json`, JSON.stringify(r, null, 2))}
          >
            JSON
          </button>
          <button
            type="button"
            className="btn small"
            onClick={async () => {
              const run = await api.startSimulation({
                architecture_id: sim.architecture_id,
                version_id: sim.architecture_version_id,
                name: `${sim.name} (rerun)`,
                config: r.run.config,
              });
              nav(`/p/${pid}/runs/${run.id}`);
            }}
          >
            <IconRefresh size={14} /> Re-run
          </button>
        </div>
      </header>

      <div className="stats">
        <Stat label="Throughput" value={`${num(s.throughput_rps)}/s`} sub={`Offered ${num(s.offered_rps)}/s`} />
        <Stat label="Median (p50)" value={ms(s.latency_ms.p50)} />
        <Stat label="p95 latency" value={ms(s.latency_ms.p95)} />
        <Stat label="p99 latency" value={ms(s.latency_ms.p99)} tone={s.latency_ms.p99 > 1000 ? "bad" : undefined} />
        <Stat
          label="Error rate"
          value={pct(s.error_rate, 2)}
          tone={s.error_rate > 0.01 ? "bad" : "good"}
          sub={Object.entries(s.failure_kinds).map(([k, v]) => `${k}: ${v}`).join(", ") || "Zero errors"}
        />
        <Stat label="Estimated cost" value={`${usd(r.costs?.hourly_cost)}/h`} sub={`${usd(r.costs?.monthly_cost, 0)} / month`} />
        {s.counters.output_tokens ? (
          <Stat label="Output tokens/s" value={num(s.counters.output_tokens / r.run.duration_s, 0)} sub={`${num(s.counters.llm_calls, 0)} LLM calls`} />
        ) : null}
        {s.counters.workflows_completed ? (
          <Stat label="Workflows" value={num(s.counters.workflows_completed, 0)} sub={`${s.counters.workflows_failed ?? 0} failed`} />
        ) : null}
      </div>

      <div className="mb">
        <Segmented
          value={tab}
          onChange={setTab}
          options={[
            { id: "Overview", label: "Overview" },
            { id: "Components", label: `Components (${comps.length})` },
            { id: "Recommendations", label: `Recommendations${recs?.length ? ` (${recs.length})` : ""}` },
            { id: "Traces", label: "Traces" },
            { id: "Events", label: "Events" },
          ]}
        />
      </div>

      {tab === "Overview" && (
        <div className="grid2">
          <Card title="Throughput & errors">
            <TimeChart
              t={ts.t}
              unit="/s"
              failures={fails}
              series={[
                { key: "a", name: "Offered", values: ts.global.arrival_rps },
                { key: "o", name: "Completed", values: ts.global.throughput_rps },
                { key: "e", name: "Errors", values: ts.global.error_rps, color: "#d70015" },
              ]}
            />
          </Card>
          <Card title="Latency percentiles">
            <TimeChart
              t={ts.t}
              unit="ms"
              failures={fails}
              series={[
                { key: "p50", values: ts.global.p50_ms },
                { key: "p95", values: ts.global.p95_ms },
                { key: "p99", values: ts.global.p99_ms },
              ]}
            />
          </Card>
          <Card title="Observed bottlenecks">
            {!r.bottlenecks.length ? (
              <Empty>No component is saturated or dominating latency.</Empty>
            ) : (
              r.bottlenecks.map((b) => (
                <div key={b.component_id} className="bneck">
                  <div className="row gap between wrap">
                    <Link className="fw600" to={`${studio}?run=${sid}&focus=${b.component_id}`}>{b.name}</Link>
                    <div className="row gap-xs wrap">
                      {b.likely_root_cause ? (
                        <Badge tone="bad">Root cause</Badge>
                      ) : b.likely_symptom_of ? (
                        <Badge>Symptom of {b.likely_symptom_of.join(", ")}</Badge>
                      ) : null}
                      {b.reasons.map((x) => <Badge key={x} tone="warn">{x.replace(/_/g, " ")}</Badge>)}
                    </div>
                  </div>
                  <div className="small evidence">
                    {Object.entries(b.evidence).map(([k, v]) => <code key={k}>{k}={v}</code>)}
                  </div>
                </div>
              ))
            )}
          </Card>
          <Card title="Latency attribution" subtitle="Mean milliseconds per request (click a bar to focus in Studio)">
            <Bars
              data={comps
                .filter((c) => c.latency_contribution_ms.queue + c.latency_contribution_ms.service > 0.01)
                .sort((a, b) => b.latency_contribution_ms.queue + b.latency_contribution_ms.service - (a.latency_contribution_ms.queue + a.latency_contribution_ms.service))
                .slice(0, 10)
                .map((c) => ({ name: c.name, ms: c.latency_contribution_ms.queue + c.latency_contribution_ms.service, id: c.id }))}
              x="name"
              y="ms"
              unit="ms"
              onClick={(d) => nav(`${studio}?run=${sid}&focus=${d.id}`)}
            />
            <div className="muted small mt-xs">
              Includes queueing; parallel branches are summed. Network adds {ms(s.network_ms_per_request)}, retries {ms(s.retry_ms_per_request)}.
            </div>
          </Card>
          {r.replications && (
            <Card title={`Replications (${r.replications.replications} runs, 95% CI)`}>
              <TableWrap>
                <table className="table">
                  <tbody>
                    {Object.entries(r.replications.metrics).map(([k, v]: any) => (
                      <tr key={k}>
                        <td>{k}</td>
                        <td className="r">{num(v.mean, 3)}</td>
                        <td className="r muted">[{num(v.low, 3)}, {num(v.high, 3)}]</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableWrap>
            </Card>
          )}
          {r.measurements && (
            <Card title="Measured components" subtitle="Captured from live adapters">
              <TableWrap>
                <table className="table">
                  <thead>
                    <tr><th>Component</th><th>Adapter</th><th className="r">Requests</th><th className="r">p50</th><th className="r">p95</th><th className="r">Errors</th></tr>
                  </thead>
                  <tbody>
                    {Object.values(r.measurements).map((m: any) => (
                      <tr key={m.component_id}>
                        <td>{m.component_id} <Badge tone="info">measured</Badge></td>
                        <td>{m.adapter}</td>
                        <td className="r">{m.requests ?? "–"}</td>
                        <td className="r">{ms(m.latency_ms?.p50)}</td>
                        <td className="r">{ms(m.latency_ms?.p95)}</td>
                        <td className="r">{m.error ?? pct(m.error_rate)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableWrap>
            </Card>
          )}
        </div>
      )}

      {tab === "Components" && (
        <Card title="Per-component metrics" subtitle="Click any row to locate the component in Studio.">
          <TableWrap>
            <table className="table">
              <thead>
                <tr>
                  <th>Component</th>
                  <th>Type</th>
                  <th className="r">Arrivals</th>
                  <th className="r">Util avg</th>
                  <th className="r">Util peak</th>
                  <th className="r">Queue peak</th>
                  <th className="r">Queue p95</th>
                  <th className="r">Latency p95</th>
                  <th className="r">Errors</th>
                  <th>Provenance</th>
                </tr>
              </thead>
              <tbody>
                {comps.map((c) => (
                  <tr key={c.id} className="click" onClick={() => nav(`${studio}?run=${sid}&focus=${c.id}`)}>
                    <td><strong>{c.name}</strong></td>
                    <td className="muted">{c.type}</td>
                    <td className="r">{num(c.arrivals, 0)}</td>
                    <td className="r">
                      <span className={c.utilisation_avg > 0.9 ? "bad fw600" : c.utilisation_avg > 0.7 ? "warn fw600" : ""}>
                        {pct(c.utilisation_avg, 0)}
                      </span>
                    </td>
                    <td className="r">{pct(c.utilisation_peak, 0)}</td>
                    <td className="r">{num(c.queue_peak, 0)}</td>
                    <td className="r">{ms(c.queue_wait_ms.p95)}</td>
                    <td className="r">{ms(c.latency_ms.p95)}</td>
                    <td className="r">{c.errors ? <span className="bad fw600">{c.errors}</span> : 0}</td>
                    <td><Badge tone={c.provenance === "simulated" ? "" : "info"}>{c.provenance}</Badge></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableWrap>
          {comps.filter((c) => c.details?.ttft_ms).map((c) => (
            <div key={c.id} className="small muted mt">
              <strong>{c.name}:</strong> TTFT p50 {ms(c.details.ttft_ms.p50)} / p95 {ms(c.details.ttft_ms.p95)}
              {c.details.tpot_ms && <> · TPOT p50 {ms(c.details.tpot_ms.p50)}</>}
              {c.details.basis && <> · {c.details.basis}</>}
            </div>
          ))}
        </Card>
      )}

      {tab === "Recommendations" && (
        <Card
          title="Recommendations"
          subtitle="Expected effects are model-based estimates. Applying creates a new immutable architecture version."
        >
          {!recs?.length ? (
            <Empty>No recommendations—no components are saturated or failing in this run.</Empty>
          ) : (
            recs.map((x) => (
              <RecommendationCard
                key={x.id}
                r={x}
                simId={sid!}
                archId={sim.architecture_id}
                onApplied={() => qc.invalidateQueries({ queryKey: ["recs", sid] })}
              />
            ))
          )}
        </Card>
      )}

      {tab === "Traces" && (
        <Card
          title="Sampled request traces"
          subtitle="Darker left segment indicates time waiting in queue before service."
          actions={
            <select value={trace} onChange={(e) => setTrace(+e.target.value)}>
              {r.traces.map((t, i) => (
                <option key={i} value={i}>{t.correlation_id} · {ms(t.latency_ms)} · {t.status}</option>
              ))}
            </select>
          }
        >
          {r.traces[trace] ? <Waterfall trace={r.traces[trace]} /> : <Empty>No traces sampled (increase trace sample rate in settings).</Empty>}
        </Card>
      )}

      {tab === "Events" && (
        <Card title="Simulation events">
          <div className="logs tall">
            {!r.events.length ? (
              <Empty>No notable events recorded during this run.</Empty>
            ) : (
              r.events.map((e, i) => (
                <div key={i} className={`log ${e.type.includes("fail") ? "bad" : e.type.includes("overload") ? "warn" : ""}`}>
                  <span className="muted mono">{e.t.toFixed(2)}s</span> {e.type} <strong>{e.component}</strong>{" "}
                  <span className="muted">{JSON.stringify(e.payload)}</span>
                </div>
              ))
            )}
          </div>
        </Card>
      )}
    </div>
  );
}

export function Compare() {
  const { pid } = useParams();
  const p = new URLSearchParams(location.search);
  const a = p.get("a")!, b = p.get("b")!;
  const { data } = useQuery({ queryKey: ["compare", a, b], queryFn: () => api.compare(a, b) });
  const ra = useResults(a).data, rb = useResults(b).data;
  if (!data || !ra || !rb) return <div className="page"><Spinner /></div>;

  const row = (label: string, d: any, f: (v: number) => string, lowerBetter = true) => {
    const better = d.delta === 0 ? "" : (d.delta < 0) === lowerBetter ? "good fw600" : "bad fw600";
    return (
      <tr>
        <td>{label}</td>
        <td className="r">{f(d.a)}</td>
        <td className="r">{f(d.b)}</td>
        <td className={`r ${better}`}>
          {d.pct == null ? f(d.delta) : `${d.pct > 0 ? "+" : ""}${d.pct.toFixed(1)}%`}
        </td>
      </tr>
    );
  };
  const t = ra.timeseries.t.length >= rb.timeseries.t.length ? ra.timeseries.t : rb.timeseries.t;

  return (
    <div className="page">
      <header className="page-h">
        <div>
          <h1 className="page-title">Run comparison</h1>
          <p className="page-sub">
            A: <Link to={`/p/${pid}/runs/${a}`}>{data.a.name}</Link> (v{data.a.version_number}) · B:{" "}
            <Link to={`/p/${pid}/runs/${b}`}>{data.b.name}</Link> (v{data.b.version_number})
          </p>
        </div>
        {data.same_seed && data.same_workload ? (
          <Badge dot tone="good">Matched seed & workload</Badge>
        ) : (
          <Badge dot tone="warn">Different seed or workload</Badge>
        )}
      </header>

      <div className="grid2">
        <Card title="Headline metrics">
          <TableWrap>
            <table className="table">
              <thead><tr><th>Metric</th><th className="r">Run A</th><th className="r">Run B</th><th className="r">Delta</th></tr></thead>
              <tbody>
                {row("Throughput", data.throughput_rps, (v) => `${num(v)}/s`, false)}
                {row("Error rate", data.error_rate, (v) => pct(v, 2))}
                {row("p50 latency", data.latency_ms.p50, ms)}
                {row("p95 latency", data.latency_ms.p95, ms)}
                {row("p99 latency", data.latency_ms.p99, ms)}
                {data.hourly_cost && row("Cost / hour", data.hourly_cost, (v) => usd(v))}
                {data.cost_per_request && row("Cost / request", data.cost_per_request, (v) => usd(v, 6))}
              </tbody>
            </table>
          </TableWrap>
        </Card>
        <Card title="p99 latency over time">
          <TimeChart
            t={t}
            unit="ms"
            series={[
              { key: "a", name: "Run A p99", values: ra.timeseries.global.p99_ms },
              { key: "b", name: "Run B p99", values: rb.timeseries.global.p99_ms },
            ]}
          />
        </Card>
        <Card title="Component utilisation" className="span2">
          <TableWrap>
            <table className="table">
              <thead>
                <tr>
                  <th>Component</th>
                  <th className="r">Util A</th>
                  <th className="r">Util B</th>
                  <th className="r">Queue p95 A</th>
                  <th className="r">Queue p95 B</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(data.components).map(([cid, c]: any) => (
                  <tr key={cid}>
                    <td>
                      <strong>{cid}</strong>{" "}
                      {!c.present[0] && <Badge tone="info">Added in B</Badge>}
                      {!c.present[1] && <Badge>Removed</Badge>}
                    </td>
                    <td className="r">{pct(c.utilisation_avg.a, 0)}</td>
                    <td className="r">{pct(c.utilisation_avg.b, 0)}</td>
                    <td className="r">{ms(c.queue_wait_p95_ms.a)}</td>
                    <td className="r">{ms(c.queue_wait_p95_ms.b)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableWrap>
        </Card>
      </div>
    </div>
  );
}

export { Markdown };
