import { Handle, NodeResizer, Position, type NodeProps } from "@xyflow/react";
import { memo } from "react";
import { useSim } from "../stores/sim";
import { useStudio } from "../stores/studio";
import { CATEGORY_COLORS, type ArchNode as ArchNodeT } from "./graph";
import { Glyph } from "./glyphs";

function summary(c: any, type: string): string {
  const k = c.config ?? {};
  const meta = useStudio.getState().types[type];
  const d = meta?.defaults ?? {};
  const v = (x: string) => k[x] ?? d[x];
  const kind = meta?.base_type || type;
  const pct = (x: number | undefined) => `${Math.round((x ?? 0) * 100)}%`;
  if (kind === "client") return `${v("rps")} rps`;
  if (kind === "gpu_server") return `${v("gpu_count")}× ${v("gpu_model")} · ${v("model")} · TP${v("tensor_parallel")}`;
  if (["llm", "multimodal_llm", "embedding_model"].includes(kind)) return v("model");
  if (kind === "postgres") return `${v("max_connections")} conns${v("read_replicas") ? ` · ${v("read_replicas")} replicas` : ""}`;
  if (kind === "redis" || kind === "semantic_cache") return `hit ${pct(v("hit_ratio"))}`;
  if (kind === "kafka" || kind === "rabbitmq") return `${v("partitions")} part · ${v("consumers")} consumers`;
  if (kind === "ai_agent") return `${v("model_calls")?.mean ?? "?"} calls/run`;
  if (kind === "agent_orchestrator") return v("pattern");
  if (kind === "load_balancer") return v("strategy");
  if (kind === "rate_limiter") return `${v("rate_per_s")} req/s · burst ${v("burst")}`;
  if (kind === "external_api") return v("rate_limit_per_s") ? `limit ${v("rate_limit_per_s")}/s` : v("provider");
  if (kind === "scheduled_job") return `every ${v("interval_s")}s · ${v("items_per_run")?.mean ?? "?"} items`;
  if (kind === "human_review") return `${pct(v("review_fraction"))} reviewed · ${v("reviewers")} reviewers`;
  if (kind === "media_model") return `${v("replicas")}× ${v("gpus_per_replica") ? v("gpu_model") : "CPU"} · ${v("unit_name")}`;
  if (kind === "renewable_supply") return `${pct(v("share_of_energy"))} of energy`;
  if (kind === "cooling_system") return `COP ${v("cop")}`;
  if (v("replicas") !== undefined && v("workers_per_replica") !== undefined) return `${v("replicas")} × ${v("workers_per_replica")} workers`;
  if (v("replicas") !== undefined) return `${v("replicas")} replicas`;
  return "";
}

function utilColor(u: number) {
  if (u >= 0.9) return "#d70015";
  if (u >= 0.7) return "#d97706";
  return "#16794b";
}

export const ArchNodeView = memo(function ArchNodeView({ id, data, selected }: NodeProps<ArchNodeT>) {
  const live = useSim((s) => s.components[id]);
  const overloaded = useSim((s) => s.overloaded[id]);
  const failed = useSim((s) => s.failed[id]);
  const issue = useStudio((s) => s.issues.find((i) => i.node_id === id));
  const meta = data.meta;
  const color = CATEGORY_COLORS[meta?.category ?? "traditional"];
  const c = data.c;
  const util = live?.util ?? live?.utilisation_avg;
  const sum = summary(c, c.type);
  const cls = [
    "anode",
    selected && "selected",
    overloaded && "overloaded",
    (failed || live?.up === 0) && "failed",
    issue && (issue.severity === "error" ? "has-error" : "has-warning"),
    c.execution_mode !== "simulated" && c.execution_mode && "real",
  ].filter(Boolean).join(" ");

  return (
    <div className={cls} style={{ ["--cat" as any]: color }} title={issue?.message}>
      {meta?.incoming?.length === 0 ? null : <Handle type="target" position={Position.Left} />}
      <div className="anode-h">
        <span className="anode-icon"><Glyph name={meta?.icon ?? "box"} size={15} /></span>
        <div className="anode-t">
          <div className="anode-name">{c.name || c.id}</div>
          <div className="anode-type">
            {meta?.label ?? c.type}
            {c.execution_mode && c.execution_mode !== "simulated" ? ` · ${c.execution_mode}` : ""}
          </div>
        </div>
      </div>
      {sum && <div className="anode-sum">{sum}</div>}
      {util !== undefined && (
        <div className="anode-live">
          <div className="bar">
            <div style={{ width: `${Math.min(100, util * 100)}%`, background: utilColor(util) }} />
          </div>
          <span className="anode-pct">{Math.round(util * 100)}%</span>
          {live?.queue > 0 && <span className="q">q {Math.round(live.queue)}</span>}
          {live?.rps !== undefined && <span>{live.rps >= 100 ? Math.round(live.rps) : live.rps.toFixed(1)}/s</span>}
          {live?.kv_cache_util !== undefined && <span>kv {Math.round(live.kv_cache_util * 100)}%</span>}
          {live?.consumer_lag !== undefined && live.consumer_lag > 0 && <span className="q">lag {Math.round(live.consumer_lag)}</span>}
        </div>
      )}
      <Handle type="source" position={Position.Right} />
    </div>
  );
});

export const GroupNodeView = memo(function GroupNodeView({ data, selected }: NodeProps<ArchNodeT>) {
  const color = CATEGORY_COLORS[data.meta?.category ?? "datacenter"];
  const cfg = data.c.config ?? {};
  const sub = cfg.region ?? cfg.zone ?? (cfg.capacity_kw ? `${cfg.capacity_kw} kW` : "");
  return (
    <div className={`gnode ${selected ? "selected" : ""}`} style={{ ["--cat" as any]: color }}>
      <NodeResizer isVisible={!!selected} minWidth={200} minHeight={120} lineStyle={{ borderColor: color }} />
      <Handle type="source" position={Position.Right} />
      <div className="gnode-h">
        <Glyph name={data.meta?.icon ?? "box"} size={14} />
        <span>{data.c.name || data.c.id}</span>
        <span className="muted">{data.meta?.label}{sub ? ` · ${sub}` : ""}</span>
      </div>
    </div>
  );
});
