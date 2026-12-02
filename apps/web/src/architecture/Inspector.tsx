import { useState } from "react";
import SchemaForm, { Field } from "../components/SchemaForm";
import { Badge, ms, pct } from "../components/ui";
import { useSim } from "../stores/sim";
import { useStudio } from "../stores/studio";
import { CATEGORY_COLORS } from "./graph";

const BEHAVIOUR_SCHEMA = {
  properties: {
    failure_rate_per_hour: { type: "number", description: "Random crash rate (Poisson, per virtual hour). Enable random failures in simulation settings." },
    mttr_s: { type: "number", description: "Mean time to recover (s)" },
    error_rate: { type: "number", description: "Intrinsic per-request failure probability (0-1)" },
  },
};
const BEHAVIOUR_DEFAULTS = { failure_rate_per_hour: 0, mttr_s: 60, error_rate: 0 };

const EDGE_SCHEMA = {
  properties: {
    network_latency_ms: { type: "number", description: "One-way propagation latency" },
    jitter_ms: { type: "number" },
    bandwidth_mbps: { type: "number" },
    reliability: { type: "number", description: "Probability a traversal succeeds (0-1)" },
    timeout_ms: { anyOf: [{ type: "number" }, { type: "null" }], description: "Per-attempt timeout" },
    retries: { type: "integer" },
    retry_backoff_ms: { type: "number" },
    order: { type: "integer", description: "Call order for sequential dependencies (lower first)" },
    weight: { type: "number", description: "Routing weight (weighted LB, model router, conditional orchestrator)" },
    condition: { anyOf: [{ type: "string" }, { type: "null" }], description: "read | write | ai | input_tokens>2000 | workload=<id>" },
  },
};
const EDGE_DEFAULTS = { network_latency_ms: 0.5, jitter_ms: 0, bandwidth_mbps: 10000, reliability: 1, retries: 0, retry_backoff_ms: 50, order: 0, weight: 1 };

function Tabs({ tabs, value, onChange }: { tabs: string[]; value: string; onChange: (t: string) => void }) {
  return <div className="tabs small">{tabs.map((t) => <button key={t} className={t === value ? "on" : ""} onClick={() => onChange(t)}>{t}</button>)}</div>;
}

export default function Inspector() {
  const { nodes, edges, selectedNode, selectedEdge, updateNode, updateEdge, types, deleteSelected, duplicateNode, issues } = useStudio();
  const [tab, setTab] = useState("Configuration");
  const live = useSim((s) => (selectedNode ? s.components[selectedNode] : undefined));
  const node = nodes.find((n) => n.id === selectedNode);
  const edge = edges.find((e) => e.id === selectedEdge);

  if (edge) {
    const c = edge.data!.c;
    const src = nodes.find((n) => n.id === c.source), tgt = nodes.find((n) => n.id === c.target);
    const cb = c.config?.circuit_breaker;
    return (
      <aside className="inspector">
        <div className="insp-h"><div><div className="insp-title">Connection</div>
          <div className="muted small">{src?.data.c.name ?? c.source} → {tgt?.data.c.name ?? c.target}</div></div>
          <button className="btn ghost danger" onClick={deleteSelected}>Delete</button></div>
        <div className="insp-body">
          <label className="field"><span>edge type</span>
            <select value={c.type} onChange={(e) => updateEdge(c.id, { type: e.target.value })}>
              {(tgt?.data.meta?.incoming ?? ["http", "rpc", "database_query", "cache_access", "message_publish", "message_consume", "inference", "agent_handoff", "tool_call", "data_transfer", "storage_access"]).map((t) => <option key={t}>{t}</option>)}
            </select></label>
          <SchemaForm schema={EDGE_SCHEMA} value={c.config ?? {}} defaults={EDGE_DEFAULTS} onChange={(config) => updateEdge(c.id, { config })} />
          <label className="field"><span>circuit breaker</span>
            <input type="checkbox" checked={!!cb} onChange={(e) => updateEdge(c.id, { config: { ...c.config, circuit_breaker: e.target.checked ? { enabled: true, failure_threshold: 0.5, min_requests: 20, window_s: 10, open_duration_s: 5 } : null } })} /></label>
          {cb && <SchemaForm schema={{ properties: { failure_threshold: { type: "number" }, min_requests: { type: "integer" }, window_s: { type: "number" }, open_duration_s: { type: "number" } } }}
            value={cb} defaults={{}} onChange={(v) => updateEdge(c.id, { config: { ...c.config, circuit_breaker: { ...cb, ...v } } })} />}
        </div>
      </aside>
    );
  }

  if (!node) {
    return (
      <aside className="inspector">
        <div className="insp-empty">
          <h4>Inspector</h4>
          <p className="muted">Select a component or connection to configure it.</p>
          <ul className="muted small hints">
            <li>Drag from a component's right handle to another component to connect them. The edge type is inferred and validated.</li>
            <li>Delete with ⌫, duplicate with ⌘D.</li>
            <li>Group components by dropping them inside a region, zone, cluster or rack.</li>
          </ul>
        </div>
      </aside>
    );
  }
  const c = node.data.c;
  const meta = types[c.type];
  const nodeIssues = issues.filter((i) => i.node_id === c.id);
  return (
    <aside className="inspector">
      <div className="insp-h" style={{ borderTopColor: CATEGORY_COLORS[meta?.category ?? "traditional"] }}>
        <div>
          <input className="insp-name" value={c.name ?? ""} onChange={(e) => updateNode(c.id, { name: e.target.value })} />
          <div className="muted small">{meta?.label} · <code>{c.id}</code></div>
        </div>
        <div className="row gap"><button className="btn ghost" title="Duplicate" onClick={() => duplicateNode(c.id)}>⧉</button>
          <button className="btn ghost danger" onClick={deleteSelected}>Delete</button></div>
      </div>
      <p className="insp-desc muted small">{meta?.description}</p>
      {nodeIssues.map((i, k) => <div key={k} className={`issue ${i.severity}`}>{i.message}</div>)}
      {live && (
        <div className="insp-live">
          <Badge tone={live.util > 0.9 ? "bad" : live.util > 0.7 ? "warn" : "good"}>util {pct(live.util ?? live.utilisation_avg, 0)}</Badge>
          {live.queue !== undefined && <Badge>queue {Math.round(live.queue)}</Badge>}
          {live.latency_ms !== undefined && <Badge>{ms(live.latency_ms)}</Badge>}
          {live.err_rps > 0 && <Badge tone="bad">{live.err_rps.toFixed(1)} err/s</Badge>}
        </div>
      )}
      <Tabs tabs={meta?.request_path ? ["Configuration", "Failure", "Execution", "Placement"] : ["Configuration", "Placement"]} value={tab} onChange={setTab} />
      <div className="insp-body">
        {tab === "Configuration" && meta && (
          <SchemaForm schema={meta.config_schema} value={c.config} defaults={meta.defaults} onChange={(config) => updateNode(c.id, { config })} />
        )}
        {tab === "Failure" && (
          <>
            <p className="muted small">Failure characteristics for random failure injection (MTBF model) and intrinsic errors.
              Scheduled failures are configured in the bottom panel.</p>
            <SchemaForm schema={BEHAVIOUR_SCHEMA} value={c.behaviour ?? {}} defaults={BEHAVIOUR_DEFAULTS} onChange={(behaviour) => updateNode(c.id, { behaviour })} />
          </>
        )}
        {tab === "Execution" && (
          <>
            <label className="field"><span>execution mode</span>
              <select value={c.execution_mode ?? "simulated"} onChange={(e) => updateNode(c.id, { execution_mode: e.target.value as any })}>
                <option>simulated</option><option>real</option><option>hybrid</option>
              </select></label>
            {c.execution_mode && c.execution_mode !== "simulated" && (
              <>
                <p className="muted small">Real components are measured through an adapter, then simulated with the measured
                  latency distribution (labelled <i>measured-derived</i>). Never put secrets here: use <code>api_key_env</code> /
                  <code>password_env</code> with an environment variable name.</p>
                <Field name="adapter" root={{}} schema={{ type: "object_json" }} value={c.adapter ?? undefined}
                  fallback={{ kind: "http", url: "http://localhost:8080/health", timeout_s: 10 }} onChange={(adapter) => updateNode(c.id, { adapter })} />
                <p className="muted small">Adapters: http, redis, postgres, kafka, docker, kubernetes, ray, langgraph, vllm.</p>
              </>
            )}
          </>
        )}
        {tab === "Placement" && (
          <>
            <label className="field"><span>region</span>
              <input value={c.metadata?.region ?? ""} placeholder="inherit from group" onChange={(e) => updateNode(c.id, { metadata: { ...c.metadata, region: e.target.value || undefined } })} /></label>
            <label className="field"><span>availability zone</span>
              <input value={c.metadata?.availability_zone ?? ""} onChange={(e) => updateNode(c.id, { metadata: { ...c.metadata, availability_zone: e.target.value || undefined } })} /></label>
            <label className="field"><span>parent group</span><input disabled value={node.parentId ?? "—"} /></label>
          </>
        )}
      </div>
    </aside>
  );
}
