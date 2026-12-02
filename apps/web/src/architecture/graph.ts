import type { Edge, Node } from "@xyflow/react";
import type { CEdge, CNode, ComponentType, Graph } from "../services/types";

export const CATEGORY_COLORS: Record<string, string> = {
  traditional: "#38bdf8",
  ai: "#a78bfa",
  compute: "#34d399",
  network: "#fbbf24",
  datacenter: "#f472b6",
};

export const ASYNC_EDGES = new Set(["message_publish", "message_consume"]);

export type ArchNodeData = { c: CNode; meta?: ComponentType };
export type ArchNode = Node<ArchNodeData>;
export type ArchEdgeData = { c: CEdge };
export type ArchEdge = Edge<ArchEdgeData>;

export function toFlow(graph: Graph, types: Record<string, ComponentType>): { nodes: ArchNode[]; edges: ArchEdge[] } {
  const byId = new Map(graph.nodes.map((n) => [n.id, n]));
  const depth = (n: CNode): number => (n.parent_id && byId.get(n.parent_id) ? 1 + depth(byId.get(n.parent_id)!) : 0);
  const sorted = [...graph.nodes].sort((a, b) => {
    const ga = types[a.type]?.is_group ? 0 : 1, gb = types[b.type]?.is_group ? 0 : 1;
    return depth(a) - depth(b) || ga - gb;
  });
  const nodes: ArchNode[] = sorted.map((n, i) => {
    const meta = types[n.type];
    const group = meta?.is_group;
    const size = n.metadata?.size;
    return {
      id: n.id,
      type: group ? "group" : "arch",
      position: n.position ?? { x: 80 + (i % 5) * 220, y: 80 + Math.floor(i / 5) * 140 },
      parentId: n.parent_id && byId.has(n.parent_id) ? n.parent_id : undefined,
      data: { c: n, meta },
      style: group ? { width: size?.width ?? 420, height: size?.height ?? 260 } : undefined,
      zIndex: group ? -1 : 1,
    };
  });
  const edges: ArchEdge[] = graph.edges.map((e) => flowEdge(e));
  return { nodes, edges };
}

export function flowEdge(e: CEdge): ArchEdge {
  const asyncEdge = ASYNC_EDGES.has(e.type);
  return {
    id: e.id, source: e.source, target: e.target, data: { c: e },
    label: e.type.replace("_", " "),
    animated: asyncEdge,
    type: "default",
    style: { strokeDasharray: e.type === "contains" ? "4 4" : undefined },
    className: `edge-${e.type}`,
  };
}

export function toGraph(nodes: ArchNode[], edges: ArchEdge[], base: Partial<Graph>): Graph {
  return {
    schema_version: "1.0",
    name: base.name ?? "Untitled",
    description: base.description ?? "",
    metadata: base.metadata ?? {},
    nodes: nodes.map((n) => {
      const c: CNode = { ...n.data.c, position: { x: Math.round(n.position.x), y: Math.round(n.position.y) }, parent_id: n.parentId ?? null };
      if (n.type === "group") {
        const w = (n.width ?? n.measured?.width ?? (n.style?.width as number)) || 420;
        const h = (n.height ?? n.measured?.height ?? (n.style?.height as number)) || 260;
        c.metadata = { ...(c.metadata ?? {}), size: { width: Math.round(w), height: Math.round(h) } };
      }
      return c;
    }),
    edges: edges.map((e) => ({ ...e.data!.c, source: e.source, target: e.target })),
  };
}

// Matched on base_type, so variants (TPU slices, Trainium, GB200, ...) behave like their core model.
const LLM_LIKE = new Set(["llm", "multimodal_llm", "model_router", "inference_gateway", "gpu_server", "embedding_model",
  "reranker", "semantic_cache", "media_model"]);
const AGENTS = new Set(["ai_agent", "agent_orchestrator"]);
const kind = (t: ComponentType) => t.base_type || t.type;

export function inferEdgeType(src: ComponentType, tgt: ComponentType): { type?: string; error?: string } {
  if (src.is_group && !tgt.is_group) return { type: "contains" };
  if (!tgt.request_path || tgt.is_group) return { error: `${tgt.label} is structural; place components inside it instead of connecting to it.` };
  if (!src.request_path) return { error: `${src.label} is not on the request path.` };
  const accepts = (t: string) => tgt.incoming === null || tgt.incoming.includes(t);
  let type = tgt.default_incoming_edge;
  if (kind(src) === "kafka" || kind(src) === "rabbitmq") type = "message_consume";
  else if (AGENTS.has(kind(src))) {
    if (LLM_LIKE.has(kind(tgt)) && accepts("inference")) type = "inference";
    else if (AGENTS.has(kind(tgt))) type = "agent_handoff";
    else if (accepts("tool_call")) type = "tool_call";
  } else if (!accepts(type)) {
    type = (tgt.incoming ?? ["http"])[0];
  }
  if (!accepts(type)) {
    return { error: `${tgt.label} accepts ${tgt.incoming?.join(", ") || "no incoming"} connections.` };
  }
  return { type };
}

export function uniqueId(prefix: string, taken: Set<string>): string {
  const base = prefix.replace(/[^a-z0-9]+/gi, "-").toLowerCase();
  let i = 1;
  while (taken.has(`${base}-${i}`)) i++;
  return `${base}-${i}`;
}
