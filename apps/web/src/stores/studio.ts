import { addEdge, applyEdgeChanges, applyNodeChanges, type Connection, type EdgeChange, type NodeChange } from "@xyflow/react";
import { create } from "zustand";
import type { CEdge, CNode, ComponentType, Graph } from "../services/types";
import { flowEdge, inferEdgeType, toFlow, toGraph, uniqueId, type ArchEdge, type ArchNode } from "../architecture/graph";

interface Issue { code: string; message: string; severity: string; node_id?: string | null; edge_id?: string | null }

interface StudioState {
  archId: string | null;
  versionNumber: number | null;
  graphMeta: Partial<Graph>;
  nodes: ArchNode[];
  edges: ArchEdge[];
  types: Record<string, ComponentType>;
  selectedNode: string | null;
  selectedEdge: string | null;
  dirty: boolean;
  issues: Issue[];
  review: any[];
  toast: { kind: "error" | "info" | "success"; text: string } | null;
  setTypes: (t: Record<string, ComponentType>) => void;
  load: (archId: string | null, graph: Graph, versionNumber?: number | null) => void;
  graph: () => Graph;
  onNodesChange: (c: NodeChange<ArchNode>[]) => void;
  onEdgesChange: (c: EdgeChange<ArchEdge>[]) => void;
  connect: (c: Connection) => void;
  addNode: (type: string, position: { x: number; y: number }, parentId?: string) => string | null;
  updateNode: (id: string, patch: Partial<CNode>) => void;
  updateEdge: (id: string, patch: Partial<CEdge>) => void;
  select: (node: string | null, edge?: string | null) => void;
  deleteSelected: () => void;
  duplicateNode: (id: string) => void;
  reparent: (id: string, parentId: string | null, position: { x: number; y: number }) => void;
  setIssues: (issues: Issue[], review?: any[]) => void;
  setToast: (t: StudioState["toast"]) => void;
  markSaved: (versionNumber: number) => void;
}

export const useStudio = create<StudioState>((set, get) => ({
  archId: null, versionNumber: null, graphMeta: {}, nodes: [], edges: [], types: {}, selectedNode: null, selectedEdge: null,
  dirty: false, issues: [], review: [], toast: null,
  setTypes: (types) => set({ types }),
  load: (archId, graph, versionNumber = null) => {
    const { nodes, edges } = toFlow(graph, get().types);
    set({ archId, versionNumber, nodes, edges, graphMeta: { name: graph.name, description: graph.description, metadata: graph.metadata },
          dirty: false, selectedNode: null, selectedEdge: null, issues: [], review: [] });
  },
  graph: () => toGraph(get().nodes, get().edges, get().graphMeta),
  onNodesChange: (changes) => set((s) => ({
    nodes: applyNodeChanges(changes, s.nodes),
    dirty: s.dirty || changes.some((c) => c.type === "position" || c.type === "remove" || c.type === "dimensions" && !!(c as any).resizing),
  })),
  onEdgesChange: (changes) => set((s) => ({ edges: applyEdgeChanges(changes, s.edges), dirty: s.dirty || changes.some((c) => c.type === "remove") })),
  connect: (conn) => {
    const s = get();
    const src = s.nodes.find((n) => n.id === conn.source), tgt = s.nodes.find((n) => n.id === conn.target);
    if (!src || !tgt || src.id === tgt.id) return;
    const st = s.types[src.data.c.type], tt = s.types[tgt.data.c.type];
    const { type, error } = inferEdgeType(st, tt);
    if (error || !type) { set({ toast: { kind: "error", text: `Cannot connect ${src.data.c.name || src.id} → ${tgt.data.c.name || tgt.id}: ${error}` } }); return; }
    if (s.edges.some((e) => e.source === src.id && e.target === tgt.id)) return;
    const c: CEdge = { id: `${src.id}--${tgt.id}`, source: src.id, target: tgt.id, type, config: {} };
    set({ edges: addEdge(flowEdge(c), s.edges), dirty: true, selectedEdge: c.id, selectedNode: null });
  },
  addNode: (type, position, parentId) => {
    const s = get();
    const meta = s.types[type];
    if (!meta) return null;
    const id = uniqueId(type, new Set(s.nodes.map((n) => n.id)));
    const c: CNode = { id, type, name: meta.label, execution_mode: "simulated", config: {}, behaviour: {}, metadata: {} };
    const node: ArchNode = {
      id, type: meta.is_group ? "group" : "arch", position, parentId, data: { c, meta },
      style: meta.is_group ? { width: 460, height: 280 } : undefined, zIndex: meta.is_group ? -1 : 1,
    };
    const nodes = meta.is_group ? [node, ...s.nodes] : [...s.nodes, node];
    set({ nodes, dirty: true, selectedNode: id, selectedEdge: null });
    return id;
  },
  updateNode: (id, patch) => set((s) => ({
    nodes: s.nodes.map((n) => (n.id === id ? { ...n, data: { ...n.data, c: { ...n.data.c, ...patch } } } : n)), dirty: true,
  })),
  updateEdge: (id, patch) => set((s) => ({
    edges: s.edges.map((e) => {
      if (e.id !== id) return e;
      const c = { ...e.data!.c, ...patch };
      return { ...flowEdge(c), selected: e.selected };
    }),
    dirty: true,
  })),
  select: (node, edge = null) => set({ selectedNode: node, selectedEdge: edge }),
  deleteSelected: () => set((s) => {
    const nid = s.selectedNode, eid = s.selectedEdge;
    if (nid) {
      const kids = new Set([nid]);
      return {
        nodes: s.nodes.filter((n) => !kids.has(n.id)).map((n) => (n.parentId === nid ? { ...n, parentId: undefined } : n)),
        edges: s.edges.filter((e) => e.source !== nid && e.target !== nid), selectedNode: null, dirty: true,
      };
    }
    if (eid) return { edges: s.edges.filter((e) => e.id !== eid), selectedEdge: null, dirty: true };
    return {};
  }),
  duplicateNode: (id) => {
    const s = get();
    const n = s.nodes.find((x) => x.id === id);
    if (!n) return;
    const nid = uniqueId(n.data.c.type, new Set(s.nodes.map((x) => x.id)));
    const c = { ...structuredClone(n.data.c), id: nid, name: `${n.data.c.name ?? n.data.meta?.label} copy` };
    set({ nodes: [...s.nodes, { ...n, id: nid, selected: false, position: { x: n.position.x + 40, y: n.position.y + 40 }, data: { ...n.data, c } }], dirty: true, selectedNode: nid });
  },
  reparent: (id, parentId, position) => set((s) => ({
    nodes: (() => {
      const moved = s.nodes.map((n) => (n.id === id ? { ...n, parentId: parentId ?? undefined, position } : n));
      // parents must precede children in the array
      const parents = moved.filter((n) => n.type === "group");
      const rest = moved.filter((n) => n.type !== "group");
      return [...parents, ...rest];
    })(),
    dirty: true,
  })),
  setIssues: (issues, review = []) => set({ issues, review }),
  setToast: (toast) => set({ toast }),
  markSaved: (versionNumber) => set({ dirty: false, versionNumber }),
}));
