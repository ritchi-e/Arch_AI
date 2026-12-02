import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { XYChart } from "../components/Charts";
import { formatLabel } from "../components/SchemaForm";
import { Badge, Card, Spinner, Stat, TableWrap, ms, num, usd } from "../components/ui";
import { api } from "../services/api";

export default function AIInfrastructure() {
  const { data: cat } = useQuery({ queryKey: ["econcat"], queryFn: api.econCatalog });
  const [f, setF] = useState({
    model: "llama-3.1-70b", gpu: "H100-SXM", gpu_count: 8, tensor_parallel: 4,
    pipeline_parallel: 1, precision: "bf16", kv_cache_dtype: "bf16",
    input_tokens: 2000, output_tokens: 300, max_num_seqs: 256, target_rps: 20,
  });
  const { data: est, error } = useQuery({ queryKey: ["gpuest", f], queryFn: () => api.gpuEstimate(f), retry: false });
  const { data: cmp } = useQuery({
    queryKey: ["cmpgpu", f.model, f.input_tokens, f.output_tokens, f.target_rps],
    queryFn: () => api.compareGpus(f.model, f.input_tokens, f.output_tokens, f.target_rps),
  });

  if (!cat) return <div className="page"><Spinner /></div>;
  const set = (k: string, v: any) => setF({ ...f, [k]: v });
  const p = est?.profile, perf = est?.performance, plan = est?.capacity_plan;

  return (
    <div className="page">
      <header className="page-h">
        <div>
          <h1 className="page-title">GPU & Inference Sizing</h1>
          <p className="page-sub">Analytical prefill/decode roofline model for KV-cache capacity, batching throughput, and accelerator cost.</p>
        </div>
      </header>

      <div className="econ">
        <Card title="Serving configuration" className="sticky-card">
          <div className="col gap-sm">
            <label className="field-stack">
              <span>Model</span>
              <select value={f.model} onChange={(e) => set("model", e.target.value)}>
                {Object.keys(cat.llm_profiles.self_hosted).map((m) => <option key={m}>{m}</option>)}
              </select>
            </label>
            <label className="field-stack">
              <span>Accelerator</span>
              <select value={f.gpu} onChange={(e) => set("gpu", e.target.value)}>
                {Object.keys(cat.gpus.items).map((m) => <option key={m}>{m}</option>)}
              </select>
            </label>
            <div className="form-2col">
              {(["gpu_count", "tensor_parallel", "pipeline_parallel", "max_num_seqs", "input_tokens", "output_tokens", "target_rps"] as const).map((k) => (
                <label key={k} className="field-stack">
                  <span>{formatLabel(k)}</span>
                  <input type="number" value={(f as any)[k]} onChange={(e) => set(k, +e.target.value)} />
                </label>
              ))}
            </div>
            <div className="form-2col">
              <label className="field-stack">
                <span>Precision</span>
                <select value={f.precision} onChange={(e) => set("precision", e.target.value)}>
                  {["bf16", "fp8", "int8", "int4"].map((m) => <option key={m}>{m}</option>)}
                </select>
              </label>
              <label className="field-stack">
                <span>KV-cache dtype</span>
                <select value={f.kv_cache_dtype} onChange={(e) => set("kv_cache_dtype", e.target.value)}>
                  {["bf16", "fp8"].map((m) => <option key={m}>{m}</option>)}
                </select>
              </label>
            </div>
          </div>
        </Card>

        <div className="col gap-lg" style={{ minWidth: 0 }}>
          {error && <Card><div className="issue error">{(error as Error).message}</div></Card>}
          {p && (
            <>
              {!p.fits && <div className="issue error">{p.reason}</div>}
              {p.fits && p.reason && <div className="issue warning">{p.reason}</div>}
              <div className="stats">
                <Stat label="Model replicas" value={p.replicas} sub={`${p.gpus_per_replica} GPU(s) each`} />
                <Stat label="Weights / replica" value={`${num(p.weight_gb)} GB`} />
                <Stat
                  label="KV capacity"
                  value={`${num(p.kv_capacity_tokens, 0)} tok`}
                  sub={`${num(p.kv_capacity_gb)} GB · ${num(p.kv_mb_per_1k_tokens, 1)} MB / 1k tok`}
                />
                <Stat label="TTFT (unloaded)" value={ms(perf.ttft_ms_unloaded)} />
                <Stat label="TPOT (unloaded)" value={ms(perf.tpot_ms_unloaded)} />
                <Stat label="Max batch (KV)" value={perf.max_batch_by_kv} />
                <Stat
                  label="Cluster ceiling"
                  value={`${num(perf.cluster_max_requests_per_s, 2)} req/s`}
                  sub={`${num(perf.per_replica_max_tokens_per_s * p.replicas, 0)} tok/s`}
                />
              </div>

              <div className="grid2">
                <Card title="Batch size vs throughput & TPOT" subtitle="Per model replica">
                  <XYChart
                    data={perf.batch_curve}
                    x="batch"
                    xLabel="Concurrent sequences"
                    lines={[
                      { key: "tokens_per_s", name: "Tokens / s" },
                      { key: "tpot_ms", name: "TPOT (ms)", axis: "right" },
                    ]}
                  />
                </Card>
                {plan && (
                  <Card title={`Capacity plan · ${f.target_rps} req/s`} subtitle="Target steady-state sizing">
                    <div className="stats" style={{ marginBottom: 12 }}>
                      <Stat label="GPUs required" value={plan.gpus_required ?? "–"} sub={`${plan.replicas_required} replicas @ 70% util`} />
                      <Stat label="GPU cost" value={`${usd(plan.gpu_hourly_cost)}/h`} sub={`${usd(plan.gpu_hourly_cost * 730, 0)} / month`} />
                    </div>
                    <p className="muted small">{plan.basis}. Validate with a discrete-event simulation for bursty arrivals and queueing.</p>
                  </Card>
                )}
              </div>
            </>
          )}

          {cmp && (
            <Card title={`Accelerator comparison · ${f.model}`} subtitle={`Ranked by hourly cost at ${f.target_rps} req/s`}>
              <TableWrap>
                <table className="table">
                  <thead>
                    <tr><th>Accelerator</th><th className="r">TP</th><th className="r">GPUs</th><th className="r">$ / hour</th><th className="r">TTFT</th><th className="r">TPOT</th></tr>
                  </thead>
                  <tbody>
                    {cmp.options.map((o: any, i: number) => (
                      <tr key={o.gpu}>
                        <td><strong>{o.gpu}</strong> {i === 0 && <Badge tone="good">Lowest cost</Badge>}</td>
                        <td className="r">{o.tensor_parallel}</td>
                        <td className="r">{o.gpus_required}</td>
                        <td className="r">{usd(o.hourly_cost)}</td>
                        <td className="r">{ms(o.ttft_ms_unloaded)}</td>
                        <td className="r">{ms(o.tpot_ms_unloaded)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableWrap>
            </Card>
          )}

          <Card title="Accelerator catalog" subtitle={`Version ${cat.gpus.version} · ${cat.gpus.notes}`}>
            <TableWrap>
              <table className="table">
                <thead>
                  <tr><th>GPU</th><th className="r">Memory</th><th className="r">Bandwidth</th><th className="r">BF16 TFLOPS</th><th className="r">TDP</th><th className="r">Rental / h</th><th>Source</th></tr>
                </thead>
                <tbody>
                  {Object.entries(cat.gpus.items).map(([k, g]: any) => (
                    <tr key={k}>
                      <td><strong>{k}</strong></td>
                      <td className="r">{g.memory_gb} GB</td>
                      <td className="r">{num(g.memory_bandwidth_gbps / 1000, 2)} TB/s</td>
                      <td className="r">{g.bf16_tflops}</td>
                      <td className="r">{g.tdp_w} W</td>
                      <td className="r">{usd(g.rental_per_hour)}</td>
                      <td className="muted small">{g.source}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableWrap>
          </Card>
        </div>
      </div>
    </div>
  );
}
