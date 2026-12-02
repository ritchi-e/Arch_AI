import {
  Background, BackgroundVariant, Controls, MiniMap, ReactFlow, ReactFlowProvider, useReactFlow, type Node,
} from "@xyflow/react";
import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import {
  IconArrowLeft, IconArrowRight, IconChevronDown, IconCopy, IconDownload, IconPanelBottom,
  IconPanelRight, IconPlus, IconShieldCheck, IconSidebar, IconUpload,
} from "../components/Icons";
import { Empty, Modal, Spinner, ago } from "../components/ui";
import { useArchitectures, useTypes } from "../hooks/queries";
import { api, download, simSocket } from "../services/api";
import type { Graph } from "../services/types";
import { useSim } from "../stores/sim";
import { useStudio } from "../stores/studio";
import { ArchNodeView, GroupNodeView } from "./ArchNode";
import BottomPanel from "./BottomPanel";
import { CATEGORY_COLORS, type ArchNode } from "./graph";
import Inspector from "./Inspector";
import Palette from "./Palette";

const nodeTypes = { arch: ArchNodeView, group: GroupNodeView };

function absolute(n: ArchNode, all: ArchNode[]): { x: number; y: number } {
  let x = n.position.x, y = n.position.y, p = n.parentId;
  while (p) {
    const parent = all.find((a) => a.id === p);
    if (!parent) break;
    x += parent.position.x; y += parent.position.y; p = parent.parentId;
  }
  return { x, y };
}

function groupAt(point: { x: number; y: number }, nodes: ArchNode[], exclude?: string): ArchNode | undefined {
  const groups = nodes.filter((n) => n.type === "group" && n.id !== exclude);
  let best: ArchNode | undefined;
  for (const g of groups) {
    const a = absolute(g, nodes);
    const w = (g.measured?.width ?? (g.style?.width as number)) || 0, h = (g.measured?.height ?? (g.style?.height as number)) || 0;
    if (point.x >= a.x && point.x <= a.x + w && point.y >= a.y && point.y <= a.y + h) {
      if (!best || w * h < ((best.measured?.width ?? 0) * (best.measured?.height ?? 0))) best = g;
    }
  }
  return best;
}

function Canvas({
  onStart, showBottom, setShowBottom,
}: {
  onStart: (o: any) => void; showBottom: boolean; setShowBottom: (v: boolean) => void;
}) {
  const s = useStudio();
  const rf = useReactFlow();
  const wrap = useRef<HTMLDivElement>(null);
  const [tab, setTab] = useState("Run");
  const [params] = useSearchParams();

  useEffect(() => {
    const focus = params.get("focus");
    if (focus) {
      const n = s.nodes.find((x) => x.id === focus);
      if (n) {
        s.select(focus);
        const a = absolute(n, s.nodes);
        setTimeout(() => rf.setCenter(a.x + 90, a.y + 40, { zoom: 1.3, duration: 500 }), 100);
      }
    }
  }, [params.get("focus"), s.nodes.length]);

  const addAt = useCallback((type: string, pos: { x: number; y: number }) => {
    const g = s.types[type]?.is_group ? undefined : groupAt(pos, s.nodes);
    if (g) {
      const a = absolute(g, s.nodes);
      s.addNode(type, { x: pos.x - a.x, y: pos.y - a.y }, g.id);
    } else s.addNode(type, pos);
  }, [s.nodes, s.types]);

  const onDrop = (e: React.DragEvent) => {
    e.preventDefault();
    const type = e.dataTransfer.getData("application/archsim");
    if (!type) return;
    addAt(type, rf.screenToFlowPosition({ x: e.clientX, y: e.clientY }));
  };

  const onNodeDragStop = (_: any, node: Node) => {
    const n = s.nodes.find((x) => x.id === node.id);
    if (!n || n.type === "group") return;
    const abs = absolute(n, s.nodes);
    const center = { x: abs.x + 90, y: abs.y + 30 };
    const g = groupAt(center, s.nodes, n.id);
    if ((g?.id ?? undefined) !== n.parentId) {
      const ga = g ? absolute(g, s.nodes) : { x: 0, y: 0 };
      s.reparent(n.id, g?.id ?? null, { x: abs.x - ga.x, y: abs.y - ga.y });
    }
  };

  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      const typing = (e.target as HTMLElement)?.closest("input,select,textarea");
      if ((e.metaKey || e.ctrlKey) && e.key === "d" && !typing && s.selectedNode) {
        e.preventDefault();
        s.duplicateNode(s.selectedNode);
      }
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [s.selectedNode]);

  return (
    <div className="studio-main">
      <div
        className="canvas"
        ref={wrap}
        onDragOver={(e) => { e.preventDefault(); e.dataTransfer.dropEffect = "move"; }}
        onDrop={onDrop}
      >
        <ReactFlow
          nodes={s.nodes}
          edges={s.edges}
          nodeTypes={nodeTypes}
          onNodesChange={s.onNodesChange}
          onEdgesChange={s.onEdgesChange}
          onConnect={s.connect}
          onNodeClick={(_, n) => s.select(n.id)}
          onEdgeClick={(_, e) => s.select(null, e.id)}
          onPaneClick={() => s.select(null)}
          onNodeDragStop={onNodeDragStop}
          deleteKeyCode={["Backspace", "Delete"]}
          fitView
          minZoom={0.1}
          maxZoom={2.5}
          defaultEdgeOptions={{ type: "default" }}
          proOptions={{ hideAttribution: true }}
        >
          <Background variant={BackgroundVariant.Dots} gap={20} size={1.1} color="#d1d1d6" />
          <MiniMap
            pannable
            zoomable
            style={{ width: 152, height: 96 }}
            nodeColor={(n: any) => CATEGORY_COLORS[n.data?.meta?.category ?? "traditional"]}
            maskColor="rgba(245, 245, 247, 0.72)"
          />
          <Controls showInteractive={false} />
        </ReactFlow>
        {!s.nodes.length && (
          <div className="canvas-empty">
            <div className="canvas-empty-pill">Drag components from the library to begin designing</div>
          </div>
        )}
      </div>
      <BottomPanel
        onStart={onStart}
        tab={tab}
        setTab={setTab}
        collapsed={!showBottom}
        onToggle={() => setShowBottom(!showBottom)}
      />
    </div>
  );
}

function ArchitecturePicker({ pid }: { pid: string }) {
  const { data, isLoading } = useArchitectures(pid);
  const nav = useNavigate();
  const qc = useQueryClient();
  const [tpls, setTpls] = useState<any[]>([]);
  useEffect(() => { api.templates().then(setTpls).catch(() => {}); }, []);

  const create = async (template?: string) => {
    const a = await api.createArchitecture(
      pid,
      template ? { template } : { name: "Untitled architecture", graph: { name: "Untitled architecture", nodes: [], edges: [] } },
    );
    qc.invalidateQueries({ queryKey: ["architectures", pid] });
    nav(`/p/${pid}/studio/${a.id}`);
  };

  if (isLoading) return <div className="page"><Spinner /></div>;

  return (
    <div className="page">
      <header className="page-h">
        <div>
          <h1 className="page-title">Studio</h1>
          <p className="page-sub">Select an architecture to edit or create a new design from a reference topology.</p>
        </div>
        <button type="button" className="btn primary" onClick={() => create()}>
          <IconPlus size={15} /> Blank architecture
        </button>
      </header>

      <section className="section">
        <div className="section-h">
          <h2>Architectures</h2>
          {data && <span className="muted small">{data.length} {data.length === 1 ? "design" : "designs"}</span>}
        </div>
        <div className="grid3">
          {data?.map((a) => (
            <Link key={a.id} to={`/p/${pid}/studio/${a.id}`} className="card link project-card">
              <div className="row between gap">
                <h3 className="truncate">{a.name}</h3>
                <span className="badge">v{a.active_version?.version_number}</span>
              </div>
              <div className="project-card-foot">
                <span>{a.active_version?.components} components · {a.version_count} {a.version_count === 1 ? "version" : "versions"}</span>
                <span className="accent-link">Open <IconArrowRight size={12} /></span>
              </div>
            </Link>
          ))}
          <button type="button" className="card link new tpl-card" onClick={() => create()}>
            <div className="row between gap">
              <h3>Blank architecture</h3>
              <IconPlus size={15} className="muted" />
            </div>
            <p className="muted small">Start from an empty canvas and add components manually.</p>
          </button>
        </div>
      </section>

      {!!tpls.length && (
        <section className="section">
          <div className="section-h">
            <div>
              <h2>Start from a template</h2>
              <p className="muted small">Add a pre-built reference architecture to this project.</p>
            </div>
          </div>
          <div className="grid3">
            {tpls.map((t) => (
              <button type="button" key={t.id} className="card link tpl-card" onClick={() => create(t.id)}>
                <h3 className="truncate">{t.name}</h3>
                <p className="muted small clamp2">{t.description}</p>
                <div className="project-card-foot">
                  <span>{t.components} components</span>
                  <span className="accent-link">Create <IconArrowRight size={12} /></span>
                </div>
              </button>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}

function Toolbar({
  onSave, onValidate, showPalette, setShowPalette, showInspector, setShowInspector, showBottom, setShowBottom,
}: {
  onSave: (label?: string) => Promise<any>;
  onValidate: () => void;
  showPalette: boolean;
  setShowPalette: (v: boolean) => void;
  showInspector: boolean;
  setShowInspector: (v: boolean) => void;
  showBottom: boolean;
  setShowBottom: (v: boolean) => void;
}) {
  const s = useStudio();
  const { pid } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const [versions, setVersions] = useState<any[] | null>(null);
  const versionRef = useRef<HTMLDivElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!versions) return;
    const onDocClick = (e: MouseEvent) => {
      if (!versionRef.current?.contains(e.target as HTMLElement)) setVersions(null);
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, [versions]);

  const importFile = async (f: File) => {
    try {
      const g = JSON.parse(await f.text()) as Graph;
      const v = await api.validateGraph(g);
      s.load(s.archId, { ...g, name: g.name ?? s.graphMeta.name ?? "Imported" }, s.versionNumber);
      useStudio.setState({ dirty: true });
      s.setIssues([...v.errors, ...v.warnings], v.review);
      s.setToast({
        kind: v.valid ? "success" : "error",
        text: v.valid ? "Imported. Save to create a new version." : `Imported with ${v.errors.length} error(s).`,
      });
    } catch (e: any) {
      s.setToast({ kind: "error", text: `Import failed: ${e.message}` });
    }
  };

  return (
    <div className="toolbar">
      <div className="toolbar-left">
        <Link to={`/p/${pid}/studio`} className="icon-btn" title="All architectures" aria-label="All architectures">
          <IconArrowLeft size={15} />
        </Link>

        <input
          className="arch-name"
          value={s.graphMeta.name ?? ""}
          aria-label="Architecture name"
          onChange={(e) => useStudio.setState({ graphMeta: { ...s.graphMeta, name: e.target.value }, dirty: true })}
        />

        <div className="dropdown-anchor" ref={versionRef}>
          <button
            type="button"
            className="btn ghost small"
            onClick={async () => setVersions(versions ? null : await api.versions(s.archId!))}
          >
            <span>v{s.versionNumber ?? "?"}</span>
            {s.dirty && <span className="unsaved-dot" title="Unsaved changes" />}
            <IconChevronDown size={13} />
          </button>
          {versions && (
            <div className="dropdown">
              <div className="dropdown-h">Version history</div>
              {versions.map((v) => (
                <button
                  key={v.id}
                  type="button"
                  onClick={async () => {
                    const a = await api.activateVersion(s.archId!, v.id);
                    s.load(a.id, a.active_version.graph, a.active_version.version_number);
                    setVersions(null);
                  }}
                >
                  <span className="fw600">v{v.version_number}</span>
                  <span className="muted small truncate">{v.label || "Saved version"}</span>
                  <span className="muted small" style={{ marginLeft: "auto" }}>{ago(v.created_at)}</span>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      <div className="toolbar-right">
        <div className="panel-toggles" role="group" aria-label="Toggle studio panels">
          <button
            type="button"
            className={`icon-btn ${showPalette ? "active" : ""}`}
            onClick={() => setShowPalette(!showPalette)}
            title="Toggle component library"
          >
            <IconSidebar size={15} />
          </button>
          <button
            type="button"
            className={`icon-btn ${showBottom ? "active" : ""}`}
            onClick={() => setShowBottom(!showBottom)}
            title="Toggle simulation console"
          >
            <IconPanelBottom size={15} />
          </button>
          <button
            type="button"
            className={`icon-btn ${showInspector ? "active" : ""}`}
            onClick={() => setShowInspector(!showInspector)}
            title="Toggle inspector"
          >
            <IconPanelRight size={15} />
          </button>
        </div>

        <span className="toolbar-sep" />

        <button type="button" className="btn small" onClick={onValidate} title="Validate architecture">
          <IconShieldCheck size={14} /> Validate
        </button>
        <button type="button" className="icon-btn" onClick={() => fileRef.current?.click()} title="Import JSON">
          <IconUpload size={15} />
        </button>
        <input
          ref={fileRef}
          type="file"
          accept="application/json"
          hidden
          onChange={(e) => e.target.files?.[0] && importFile(e.target.files[0])}
        />
        <button
          type="button"
          className="icon-btn"
          title="Export JSON"
          onClick={() => download(`${(s.graphMeta.name ?? "architecture").replace(/\W+/g, "_")}.json`, JSON.stringify(s.graph(), null, 2))}
        >
          <IconDownload size={15} />
        </button>
        <button
          type="button"
          className="icon-btn"
          title="Duplicate architecture"
          onClick={async () => {
            const a = await api.duplicate(s.archId!);
            qc.invalidateQueries({ queryKey: ["architectures", pid] });
            nav(`/p/${pid}/studio/${a.id}`);
          }}
        >
          <IconCopy size={15} />
        </button>

        <button type="button" className="btn primary small" disabled={!s.dirty} onClick={() => onSave()}>
          Save version
        </button>
      </div>
    </div>
  );
}

export default function Studio() {
  const { pid, aid } = useParams();
  const types = useTypes();
  const s = useStudio();
  const sim = useSim();
  const qc = useQueryClient();
  const [params] = useSearchParams();
  const [loading, setLoading] = useState(true);
  const [showPalette, setShowPalette] = useState(() => window.innerWidth >= 1120);
  const [showInspector, setShowInspector] = useState(() => window.innerWidth >= 1320);
  const [showBottom, setShowBottom] = useState(true);
  const wsRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    if (s.selectedNode || s.selectedEdge) setShowInspector(true);
  }, [s.selectedNode, s.selectedEdge]);

  useEffect(() => {
    if (Object.keys(types).length) s.setTypes(types);
  }, [Object.keys(types).length]);

  useEffect(() => {
    if (!aid || !Object.keys(types).length) return;
    setLoading(true);
    api.architecture(aid).then((a) => {
      useStudio.getState().setTypes(types);
      useStudio.getState().load(a.id, a.active_version.graph, a.active_version.version_number);
      setLoading(false);
    });
    const run = params.get("run");
    if (run) {
      api.results(run).then((r) => {
        const comps: Record<string, any> = {};
        for (const [cid, c] of Object.entries(r.components)) {
          comps[cid] = { util: c.utilisation_avg, queue: c.queue_peak, rps: c.throughput_rps, err_rps: c.errors / r.run.duration_s };
        }
        useSim.setState({ components: comps, runId: run, status: "completed" });
      }).catch(() => {});
    } else if (useSim.getState().runId && !["running", "queued", "paused"].includes(useSim.getState().status)) {
      sim.reset();
    }
  }, [aid, Object.keys(types).length]);

  useEffect(() => () => wsRef.current?.close(), []);

  useEffect(() => {
    if (!s.toast) return;
    const t = setTimeout(() => s.setToast(null), 5000);
    return () => clearTimeout(t);
  }, [s.toast]);

  const save = async (label = "") => {
    const a = await api.saveArchitecture(s.archId!, s.graph(), label, s.graphMeta.name);
    s.markSaved(a.active_version.version_number);
    qc.invalidateQueries({ queryKey: ["architectures", pid] });
    return a;
  };

  const validate = async () => {
    const v = await api.validateGraph(s.graph());
    s.setIssues([...v.errors, ...v.warnings], v.review);
    s.setToast({
      kind: v.valid ? "success" : "error",
      text: v.valid
        ? `Architecture valid · ${v.warnings.length} warning(s), ${v.review.length} review note(s).`
        : `${v.errors.length} validation error(s) found.`,
    });
    return v;
  };

  const start = async (opts: any) => {
    try {
      const v = await validate();
      if (!v.valid) return;
      if (s.dirty) await save("Saved before run");
      const cfg = useStudio.getState().graphMeta.metadata?.simulation ?? {};
      const run = await api.startSimulation({
        architecture_id: s.archId,
        config: cfg,
        name: `${s.graphMeta.name} v${useStudio.getState().versionNumber}`,
        ...opts,
      });
      sim.start(run.id);
      setShowBottom(true);
      wsRef.current?.close();
      wsRef.current = simSocket(run.id, (m) => {
        useSim.getState().onMessage(m);
        if (m.type === "simulation.completed") {
          qc.invalidateQueries({ queryKey: ["simulations", pid] });
          api.results(run.id).then((r) => {
            const comps: Record<string, any> = {};
            for (const [cid, c] of Object.entries(r.components)) {
              comps[cid] = { util: c.utilisation_avg, queue: c.queue_peak, rps: c.throughput_rps, err_rps: c.errors / r.run.duration_s };
            }
            useSim.setState({ components: comps });
          });
        }
      });
    } catch (e: any) {
      s.setToast({ kind: "error", text: e.message });
    }
  };

  if (!aid) return <ArchitecturePicker pid={pid!} />;
  return (
    <div className="studio">
      <Toolbar
        onSave={save}
        onValidate={validate}
        showPalette={showPalette}
        setShowPalette={setShowPalette}
        showInspector={showInspector}
        setShowInspector={setShowInspector}
        showBottom={showBottom}
        setShowBottom={setShowBottom}
      />
      <div className="studio-body">
        {showPalette && (
          <Palette onAdd={(t) => s.addNode(t, { x: 200 + Math.random() * 200, y: 120 + Math.random() * 200 })} />
        )}
        {loading ? (
          <div className="studio-main"><Empty><Spinner /></Empty></div>
        ) : (
          <ReactFlowProvider>
            <Canvas onStart={start} showBottom={showBottom} setShowBottom={setShowBottom} />
          </ReactFlowProvider>
        )}
        {showInspector && <Inspector />}
      </div>
      {s.toast && (
        <div className={`toast ${s.toast.kind}`} onClick={() => s.setToast(null)}>
          {s.toast.text}
        </div>
      )}
    </div>
  );
}

export { Modal };
