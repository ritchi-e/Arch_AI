"""Architecture graph validation.

Errors block simulation; warnings are surfaced to the user and the assistant.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

import networkx as nx

from engine.catalog import Catalog, default_catalog
from engine.components import registry
from engine.graph.models import Architecture, EdgeType

ASYNC_EDGES = {EdgeType.message_publish, EdgeType.message_consume, EdgeType.contains}
GPU_TYPES = {"gpu_server", "inference_server", "gpu_instance"}
K = registry.kind_of
INFERENCE_TARGETS = {"llm", "multimodal_llm", "model_router", "inference_gateway", "embedding_model", "reranker",
                     "rag_pipeline"} | GPU_TYPES


@dataclass
class Issue:
    code: str
    message: str
    severity: str = "error"
    node_id: str | None = None
    edge_id: str | None = None


@dataclass
class ValidationReport:
    errors: list[Issue] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return not self.errors

    def err(self, code: str, msg: str, **kw: Any) -> None:
        self.errors.append(Issue(code, msg, "error", **kw))

    def warn(self, code: str, msg: str, **kw: Any) -> None:
        self.warnings.append(Issue(code, msg, "warning", **kw))

    def to_dict(self) -> dict[str, Any]:
        return {"valid": self.valid, "errors": [asdict(i) for i in self.errors],
                "warnings": [asdict(i) for i in self.warnings]}


def validate_architecture(arch: Architecture, catalog: Catalog | None = None,
                          for_simulation: bool = False) -> ValidationReport:
    cat = catalog or default_catalog()
    rep = ValidationReport()
    ids: set[str] = set()
    types: dict[str, str] = {}
    for n in arch.nodes:
        if n.id in ids:
            rep.err("duplicate_node", f"Duplicate component id '{n.id}'", node_id=n.id)
        ids.add(n.id)
        types[n.id] = n.type
        if not registry.has(n.type):
            rep.err("unknown_type", f"Unknown component type '{n.type}'", node_id=n.id)
            continue
        cls = registry.get(n.type)
        for msg in cls.validate_config(n.config):
            rep.err("invalid_config", f"{n.name or n.id}: {msg}", node_id=n.id)
        if n.parent_id and n.parent_id not in {x.id for x in arch.nodes}:
            rep.err("missing_parent", f"{n.id}: parent '{n.parent_id}' does not exist", node_id=n.id)

    edge_ids: set[str] = set()
    for e in arch.edges:
        if e.id in edge_ids:
            rep.err("duplicate_edge", f"Duplicate edge id '{e.id}'", edge_id=e.id)
        edge_ids.add(e.id)
        if e.source not in ids or e.target not in ids:
            rep.err("dangling_edge", f"Edge {e.id} references a missing component", edge_id=e.id)
            continue
        if e.source == e.target:
            rep.err("self_loop", f"Edge {e.id} connects {e.source} to itself", edge_id=e.id)
            continue
        tt, st = types[e.target], types[e.source]
        if not registry.has(tt) or not registry.has(st):
            continue
        tcls, scls = registry.get(tt), registry.get(st)
        if e.type == EdgeType.contains:
            if not scls.is_group and scls.request_path:
                rep.err("invalid_edge", f"'contains' edges must start at a group/infrastructure component ({e.id})",
                        edge_id=e.id)
            continue
        if not scls.request_path:
            rep.err("invalid_edge", f"{scls.label} '{e.source}' is not on the request path; use a 'contains' edge "
                    f"or parent grouping", edge_id=e.id)
            continue
        if not tcls.request_path:
            rep.err("invalid_edge", f"{tcls.label} '{e.target}' cannot receive {e.type.value} traffic; "
                    f"group components inside it instead", edge_id=e.id)
            continue
        if tcls.incoming is not None and e.type.value not in tcls.incoming:
            allowed = ", ".join(sorted(tcls.incoming)) or "nothing (entry point)"
            rep.err("invalid_edge_type", f"{tcls.label} '{e.target}' accepts {allowed} edges, not "
                    f"{e.type.value} (edge {e.id})", edge_id=e.id)
        if e.type == EdgeType.message_consume and st not in ("kafka", "rabbitmq"):
            rep.err("invalid_edge_type", f"message_consume edges must start at a message queue (edge {e.id})",
                    edge_id=e.id)

    if rep.errors:
        return rep

    # -- graph-level checks ---------------------------------------------------
    g = nx.DiGraph()
    for n in arch.nodes:
        g.add_node(n.id)
    for e in arch.edges:
        if e.type not in ASYNC_EDGES:
            g.add_edge(e.source, e.target)
    try:
        cycle = nx.find_cycle(g)
        rep.err("sync_cycle", "Synchronous call cycle: " + " -> ".join(a for a, _ in cycle) + " (requests would recurse "
                "forever; break it with a message queue)", node_id=cycle[0][0])
    except nx.NetworkXNoCycle:
        pass

    clients = [n.id for n in arch.nodes if n.type == "client"]
    sources = clients + [n.id for n in arch.nodes if registry.has(n.type) and registry.get(n.type).is_source]
    if for_simulation and not sources:
        rep.err("no_client", "Add a Client (or a scheduled job): traffic enters the architecture through them")
    full = nx.DiGraph()
    full.add_nodes_from(g.nodes)
    for e in arch.edges:
        if e.type != EdgeType.contains:
            full.add_edge(e.source, e.target)
    reachable: set[str] = set()
    for c in sources:
        reachable |= {c} | nx.descendants(full, c)

    by_id = arch.node_map()
    for n in arch.nodes:
        cls = registry.get(n.type)
        outs = [e for e in arch.out_edges(n.id) if e.type != EdgeType.contains]
        cfg = cls.parse_config(n.config)
        if cls.request_path and sources and n.id not in reachable and n.id not in sources:
            rep.warn("unreachable", f"{n.name or n.id} is not reachable from any client or job", node_id=n.id)
        if n.type == "client" and not outs:
            rep.err("client_unconnected", f"Client '{n.id}' has no outgoing connection", node_id=n.id)
        if K(n.type) == "load_balancer":
            if not outs:
                rep.err("lb_no_backends", f"Load balancer '{n.id}' has no backends", node_id=n.id)
            elif len(outs) == 1:
                rep.warn("lb_single_backend", f"Load balancer '{n.id}' has a single backend (no redundancy)",
                         node_id=n.id)
        if n.type == "ai_agent" and not any(e.type == EdgeType.inference for e in outs):
            rep.err("agent_no_model", f"Agent '{n.id}' needs an inference edge to an LLM or model server",
                    node_id=n.id)
        if K(n.type) in ("kafka", "rabbitmq") and not outs:
            rep.warn("queue_no_consumers", f"{cls.label} '{n.id}' has no consumers; messages will accumulate",
                     node_id=n.id)
        if K(n.type) == "kafka" and getattr(cfg, "consumers", 0) > getattr(cfg, "partitions", 0):
            rep.warn("idle_consumers", f"Kafka '{n.id}': {cfg.consumers} consumers but only {cfg.partitions} "
                     f"partitions; extra consumers sit idle", node_id=n.id)
        if K(n.type) in ("llm", "multimodal_llm"):
            backends = [e for e in outs if K(types.get(e.target, "")) in GPU_TYPES | {"inference_gateway", "llm"}]
            if not backends and cfg.model not in cat.hosted_models:
                rep.err("llm_unknown_model", f"LLM '{n.id}': '{cfg.model}' is not a hosted model; connect a GPU "
                        f"inference server or pick one of {', '.join(cat.hosted_models)}", node_id=n.id)
        if K(n.type) in GPU_TYPES:
            from engine.inference.model_profiles import build_profile
            try:
                prof = build_profile(cat, cfg.model, cfg.gpu_model, cfg.gpu_count, cfg.tensor_parallel,
                                     cfg.pipeline_parallel, cfg.precision, cfg.kv_cache_dtype,
                                     cfg.gpu_memory_utilization)
                if not prof.fits:
                    rep.err("model_does_not_fit", f"{n.name or n.id}: {prof.reason}", node_id=n.id)
                elif prof.reason:
                    rep.warn("gpu_waste", f"{n.name or n.id}: {prof.reason}", node_id=n.id)
            except KeyError as exc:
                rep.err("unknown_hardware", f"{n.name or n.id}: {exc.args[0]}", node_id=n.id)
        inst = getattr(cfg, "instance_type", None)
        if inst and inst not in cat.instances:
            rep.warn("unknown_instance", f"{n.name or n.id}: instance type '{inst}' not in pricing catalogue; "
                     "cost will be 0", node_id=n.id)
        if for_simulation and n.execution_mode.value != "simulated" and not n.adapter:
            rep.warn("no_adapter", f"{n.name or n.id} is marked {n.execution_mode.value} but has no adapter "
                     "settings; it will be simulated", node_id=n.id)
        if n.parent_id and by_id.get(n.parent_id) and not registry.get(by_id[n.parent_id].type).is_group:
            rep.warn("parent_not_group", f"{n.id}: parent '{n.parent_id}' is not a grouping component", node_id=n.id)
    return rep
