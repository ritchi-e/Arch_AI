import { useState } from "react";
import { IconCopy, IconTrash } from "../components/Icons";
import SchemaForm, { Field } from "../components/SchemaForm";
import { Badge, Segmented, ms, pct } from "../components/ui";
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

export default function Inspector() {
  const { nodes, edges, selectedNode, selectedEdge, updateNode, updateEdge, types, deleteSelected, duplicateNode, issues } = useStudio();
  const [tab, setTab] = useState("Config");
  const live = useSim((s) => (selectedNode ? s.components[selectedNode] : undefined));
  const node = nodes.find((n) => n.id === selectedNode);
  const edge = edges.find((e) => e.id === selectedEdge);

  if (edge) {
    const c = edge.data!.c;
    const src = nodes.find((n) => n.id === c.source), tgt = nodes.find((n) => n.id === c.target);
    const cb = c.config?.circuit_breaker;
    return (
      <aside className="inspector">
        <div className="insp-h">
          <div className="insp-h-title">
            <div className="insp-title">Connection</div>
            <div className="muted small truncate">
              {src?.data.c.name ?? c.source} → {tgt?.data.c.name ?? c.target}
            </div>
          </div>
          <button type="button" className="icon-btn danger" onClick={deleteSelected} title="Delete connection">
            <IconTrash size={15} />
          </button>
        </div>
        <div className="insp-body">
          <label className="field">
            <span>Edge type</span>
            <select value={c.type} onChange={(e) => updateEdge(c.id, { type: e.target.value })}>
              {(tgt?.data.meta?.incoming ?? [
                "http", "rpc", "database_query", "cache_access", "message_publish",
                "message_consume", "inference", "agent_handoff", "tool_call", "data_transfer", "storage_access",
              ]).map((t) => <option key={t}>{t}</option>)}
            </select>
          </label>
          <SchemaForm schema={EDGE_SCHEMA} value={c.config ?? {}} defaults={EDGE_DEFAULTS} onChange={(config) => updateEdge(c.id, { config })} />
          <label className="field field-bool">
            <span>Circuit breaker</span>
            <input
              type="checkbox"
              checked={!!cb}
              onChange={(e) =>
                updateEdge(c.id, {
                  config: {
                    ...c.config,
                    circuit_breaker: e.target.checked
                      ? { enabled: true, failure_threshold: 0.5, min_requests: 20, window_s: 10, open_duration_s: 5 }
                      : null,
                  },
                })
              }
            />
          </label>
          {cb && (
            <fieldset className="subform">
              <legend>Circuit breaker policy</legend>
              <SchemaForm
                schema={{
                  properties: {
                    failure_threshold: { type: "number" },
                    min_requests: { type: "integer" },
                    window_s: { type: "number" },
                    open_duration_s: { type: "number" },
                  },
                }}
                value={cb}
                defaults={{}}
                onChange={(v) => updateEdge(c.id, { config: { ...c.config, circuit_breaker: { ...cb, ...v } } })}
              />
            </fieldset>
          )}
        </div>
      </aside>
    );
  }

  if (!node) {
    return (
      <aside className="inspector">
        <div className="insp-empty">
          <h3>Inspector</h3>
          <p className="muted small">Select a component or connection on the canvas to view and edit its parameters.</p>
          <div className="insp-tips">
            <div className="insp-tip"><strong>Connect</strong><span>Drag from a node's right handle to another node. Edge types are validated automatically.</span></div>
            <div className="insp-tip"><strong>Shortcuts</strong><span>Delete with Backspace, duplicate with Cmd/Ctrl+D.</span></div>
            <div className="insp-tip"><strong>Grouping</strong><span>Drop components inside a region, zone, cluster, or rack.</span></div>
          </div>
        </div>
      </aside>
    );
  }

  const c = node.data.c;
  const meta = types[c.type];
  const nodeIssues = issues.filter((i) => i.node_id === c.id);
  const availTabs = meta?.request_path
    ? [
        { id: "Config", label: "Config" },
        { id: "Failure", label: "Failure" },
        { id: "Execution", label: "Execution" },
        { id: "Placement", label: "Region" },
      ]
    : [
        { id: "Config", label: "Config" },
        { id: "Placement", label: "Region" },
      ];
  const activeTab = availTabs.some((t) => t.id === tab) ? tab : "Config";

  return (
    <aside className="inspector">
      <div className="insp-h">
        <div className="insp-h-title">
          <div className="row gap-xs">
            <span className="dot" style={{ background: CATEGORY_COLORS[meta?.category ?? "traditional"], flexShrink: 0 }} />
            <input
              className="insp-name"
              value={c.name ?? ""}
              aria-label="Component name"
              onChange={(e) => updateNode(c.id, { name: e.target.value })}
            />
          </div>
          <div className="muted small truncate" style={{ marginTop: 2 }}>
            {meta?.label} · <code>{c.id}</code>
          </div>
        </div>
        <div className="row gap-xs" style={{ flexShrink: 0 }}>
          <button type="button" className="icon-btn" title="Duplicate" onClick={() => duplicateNode(c.id)}>
            <IconCopy size={14} />
          </button>
          <button type="button" className="icon-btn danger" title="Delete" onClick={deleteSelected}>
            <IconTrash size={14} />
          </button>
        </div>
      </div>

      {meta?.description && <p className="insp-desc muted small">{meta.description}</p>}

      {!!nodeIssues.length && (
        <div className="insp-issues">
          {nodeIssues.map((i, k) => <div key={k} className={`issue ${i.severity}`}>{i.message}</div>)}
        </div>
      )}

      {live && (
        <div className="insp-live">
          <Badge dot tone={live.util > 0.9 ? "bad" : live.util > 0.7 ? "warn" : "good"}>
            Util {pct(live.util ?? live.utilisation_avg, 0)}
          </Badge>
          {live.queue !== undefined && <Badge>Queue {Math.round(live.queue)}</Badge>}
          {live.latency_ms !== undefined && <Badge>{ms(live.latency_ms)}</Badge>}
          {live.err_rps > 0 && <Badge tone="bad">{live.err_rps.toFixed(1)} err/s</Badge>}
        </div>
      )}

      <div className="insp-tabs">
        <Segmented small options={availTabs} value={activeTab} onChange={setTab} />
      </div>

      <div className="insp-body">
        {activeTab === "Config" && meta && (
          <SchemaForm
            schema={meta.config_schema}
            value={c.config}
            defaults={meta.defaults}
            onChange={(config) => updateNode(c.id, { config })}
          />
        )}
        {activeTab === "Failure" && (
          <>
            <p className="muted small mb-sm">
              Random failure parameters (MTBF model) and intrinsic error rate. Scheduled failures are configured in the bottom console.
            </p>
            <SchemaForm
              schema={BEHAVIOUR_SCHEMA}
              value={c.behaviour ?? {}}
              defaults={BEHAVIOUR_DEFAULTS}
              onChange={(behaviour) => updateNode(c.id, { behaviour })}
            />
          </>
        )}
        {activeTab === "Execution" && (
          <>
            <label className="field">
              <span>Execution mode</span>
              <select
                value={c.execution_mode ?? "simulated"}
                onChange={(e) => updateNode(c.id, { execution_mode: e.target.value as any })}
              >
                <option value="simulated">Simulated</option>
                <option value="real">Real</option>
                <option value="hybrid">Hybrid</option>
              </select>
            </label>
            {c.execution_mode && c.execution_mode !== "simulated" && (
              <>
                <div className="callout mt-sm mb-sm">
                  Real components are measured through an adapter, then extrapolated with the measured distribution. Never enter inline secrets—use <code>api_key_env</code> or <code>password_env</code>.
                </div>
                <Field
                  name="adapter"
                  root={{}}
                  schema={{ type: "object_json" }}
                  value={c.adapter ?? undefined}
                  fallback={{ kind: "http", url: "http://localhost:8080/health", timeout_s: 10 }}
                  onChange={(adapter) => updateNode(c.id, { adapter })}
                />
                <p className="muted small mt-sm">Adapters: http, redis, postgres, kafka, docker, kubernetes, ray, langgraph, vllm.</p>
              </>
            )}
          </>
        )}
        {activeTab === "Placement" && (
          <>
            <label className="field">
              <span>Region</span>
              <input
                value={c.metadata?.region ?? ""}
                placeholder="Inherit from group"
                onChange={(e) => updateNode(c.id, { metadata: { ...c.metadata, region: e.target.value || undefined } })}
              />
            </label>
            <label className="field">
              <span>Availability zone</span>
              <input
                value={c.metadata?.availability_zone ?? ""}
                placeholder="Optional"
                onChange={(e) => updateNode(c.id, { metadata: { ...c.metadata, availability_zone: e.target.value || undefined } })}
              />
            </label>
            <label className="field">
              <span>Parent group</span>
              <input disabled value={node.parentId ?? "None"} />
            </label>
          </>
        )}
      </div>
    </aside>
  );
}
