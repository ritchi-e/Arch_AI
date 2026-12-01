"""Built-in architecture templates (also used by examples, challenges and tests)."""
from __future__ import annotations

import copy
from collections import defaultdict, deque
from typing import Any

from engine.components import registry


def _n(id_: str, type_: str, name: str = "", parent: str | None = None, **config: Any) -> dict[str, Any]:
    d = {"id": id_, "type": type_, "name": name or registry.get(type_).label, "config": config}
    if parent:
        d["parent_id"] = parent
    return d


def _e(src: str, tgt: str, type_: str | None = None, **config: Any) -> dict[str, Any]:
    t = type_ or registry.get("client").default_incoming_edge
    return {"id": f"{src}--{tgt}", "source": src, "target": tgt, "type": t, "config": config}


def _auto(arch: dict[str, Any]) -> dict[str, Any]:
    """Assign positions: layered left-to-right by request depth; grouped nodes laid out inside parents."""
    nodes = {n["id"]: n for n in arch["nodes"]}
    out = defaultdict(list)
    indeg = defaultdict(int)
    for e in arch["edges"]:
        if e["type"] == "contains":
            continue
        out[e["source"]].append(e["target"])
        indeg[e["target"]] += 1
    depth = {}
    q = deque([n for n in nodes if indeg[n] == 0 and not nodes[n].get("parent_id")
               and registry.get(nodes[n]["type"]).request_path])
    for n in q:
        depth[n] = 0
    while q:
        cur = q.popleft()
        for t in out[cur]:
            if depth.get(t, -1) < depth[cur] + 1 and depth[cur] < 20:
                depth[t] = depth[cur] + 1
                q.append(t)
    groups = [n for n in nodes.values() if registry.get(n["type"]).is_group]
    rows = defaultdict(int)
    for nid, n in nodes.items():
        if n.get("position") or registry.get(n["type"]).is_group:
            continue
        d = depth.get(nid, 0)
        if n.get("parent_id"):
            continue
        n["position"] = {"x": 60 + d * 250, "y": 60 + rows[d] * 120}
        rows[d] += 1
    gy = 60 + max(rows.values(), default=1) * 120 + 60
    gx = 60
    for g in groups:
        kids = [n for n in nodes.values() if n.get("parent_id") == g["id"] and not registry.get(n["type"]).is_group]
        cols = 3
        for i, k in enumerate(kids):
            k["position"] = {"x": 30 + (i % cols) * 220, "y": 50 + (i // cols) * 110}
        w = 60 + min(cols, max(1, len(kids))) * 220
        h = 90 + ((len(kids) + cols - 1) // cols) * 110
        g.setdefault("metadata", {})["size"] = {"width": w, "height": max(h, 160)}
        if not g.get("position"):
            if g.get("parent_id"):
                g["position"] = {"x": 30, "y": 50}
            else:
                g["position"] = {"x": gx, "y": gy}
                gx += w + 60
    return arch


def first_experiment() -> dict[str, Any]:
    nodes = [_n("client", "client", "Users", rps=400),
             _n("lb", "load_balancer", "Load Balancer")]
    edges = [_e("client", "lb", "http")]
    for i in (1, 2, 3):
        nodes.append(_n(f"app{i}", "app_server", f"App Server {i}", workers_per_replica=8,
                        service_time_ms={"type": "lognormal", "mean": 15, "cv": 0.5}))
        edges.append(_e("lb", f"app{i}", "http"))
        edges.append(_e(f"app{i}", "db", "database_query"))
    nodes.append(_n("db", "postgres", "PostgreSQL", max_connections=24))
    return _auto({"name": "First experiment: LB + 3 app servers + DB",
                  "description": "Task 8 validation architecture. Ramp traffic to observe app-server saturation, "
                                 "database saturation and tail-latency growth.",
                  "nodes": nodes, "edges": edges,
                  "simulation": {"duration_s": 120, "warmup_s": 5,
                                 "workloads": [{"id": "ramp", "entry_node": "client",
                                                "pattern": {"type": "ramp", "rps": 200, "peak_rps": 1600}}]}})


def cached_web_app() -> dict[str, Any]:
    nodes = [
        _n("users", "client", "Web users", rps=1500, read_ratio=0.9),
        _n("cdn", "cdn", "CDN", hit_ratio=0.6),
        _n("gw", "api_gateway", "API Gateway"),
        _n("lb", "load_balancer", "Load Balancer", strategy="least_connections"),
        _n("api", "app_server", "API Service", replicas=4, workers_per_replica=32, instance_type="general-8vcpu"),
        _n("cache", "redis", "Redis", hit_ratio=0.85),
        _n("db", "postgres", "PostgreSQL", read_replicas=1, max_connections=100),
        _n("events", "kafka", "Kafka", partitions=12, consumers=12),
        _n("workers", "distributed_workers", "Event Workers", replicas=3, workers_per_replica=4,
           service_time_ms={"type": "lognormal", "mean": 40, "cv": 0.6}),
        _n("s3", "object_storage", "Object Storage", stored_tb=20),
    ]
    edges = [
        _e("users", "cdn", "http"), _e("cdn", "gw", "http"), _e("gw", "lb", "http"), _e("lb", "api", "http"),
        _e("api", "cache", "cache_access", order=0), _e("api", "db", "database_query", order=1, timeout_ms=1000),
        _e("api", "events", "message_publish", order=2, condition="write"),
        _e("events", "workers", "message_consume"), _e("workers", "s3", "storage_access"),
    ]
    return _auto({"name": "Cached web application", "description": "CDN, gateway, cache-aside, read replica and "
                  "asynchronous event processing via Kafka.", "nodes": nodes, "edges": edges})


def rag_chatbot() -> dict[str, Any]:
    nodes = [
        _n("users", "client", "Chat users", rps=40, ai_requests=True),
        _n("gw", "api_gateway", "API Gateway"),
        _n("chat", "app_server", "Chat Service", replicas=2, blocking_io=False, workers_per_replica=500,
           service_time_ms={"type": "lognormal", "mean": 5, "cv": 0.4}),
        _n("guard", "guardrail_service", "Guardrails", replicas=2),
        _n("rag", "rag_pipeline", "RAG Pipeline", retrieved_context_tokens=2500),
        _n("embed", "embedding_model", "Embeddings"),
        _n("vdb", "vector_db", "Vector DB", vectors_millions=50, replicas=2),
        _n("rerank", "reranker", "Reranker", replicas=2),
        _n("llm", "llm", "LLM", model="hosted-balanced", max_concurrency=200),
    ]
    edges = [
        _e("users", "gw", "http"), _e("gw", "chat", "http"), _e("chat", "guard", "http", order=0),
        _e("chat", "rag", "http", order=1),
        _e("rag", "embed", "inference", order=0), _e("rag", "vdb", "database_query", order=1),
        _e("rag", "rerank", "inference", order=2), _e("rag", "llm", "inference", order=3, timeout_ms=60000),
    ]
    return _auto({"name": "RAG chatbot", "description": "Retrieval-augmented generation with guardrails.",
                  "nodes": nodes, "edges": edges,
                  "simulation": {"duration_s": 120, "workloads": [{"id": "chat", "entry_node": "users",
                                 "pattern": {"type": "constant", "rps": 40},
                                 "ai": {"input_tokens": {"type": "lognormal", "mean": 400, "cv": 0.5},
                                        "output_tokens": {"type": "lognormal", "mean": 350, "cv": 0.5}}}]}})


def multi_agent() -> dict[str, Any]:
    nodes = [
        _n("users", "client", "Analysts", rps=2, ai_requests=True),
        _n("api", "app_server", "Workflow API", blocking_io=False, workers_per_replica=1000, replicas=2),
        _n("orch", "agent_orchestrator", "Supervisor", pattern="supervisor"),
        _n("research", "ai_agent", "Research Agent", model_calls={"type": "constant", "mean": 4}),
        _n("analysis", "ai_agent", "Analysis Agent", model_calls={"type": "constant", "mean": 3}),
        _n("writer", "ai_agent", "Writer Agent", model_calls={"type": "constant", "mean": 2},
           output_tokens={"type": "lognormal", "mean": 900, "cv": 0.4}),
        _n("router", "model_router", "Model Router"),
        _n("small", "llm", "Small model", model="hosted-small"),
        _n("frontier", "llm", "Frontier model", model="hosted-frontier", max_concurrency=400),
        _n("search", "search_engine", "Web Search"),
        _n("vdb", "vector_db", "Knowledge Base"),
    ]
    edges = [
        _e("users", "api", "http"), _e("api", "orch", "http", timeout_ms=600000),
        _e("orch", "frontier", "inference"),
        _e("orch", "research", "agent_handoff"), _e("orch", "analysis", "agent_handoff"),
        _e("orch", "writer", "agent_handoff"),
        _e("research", "router", "inference"), _e("analysis", "router", "inference"),
        _e("writer", "frontier", "inference"),
        _e("router", "small", "inference", condition="input_tokens<3000", weight=1),
        _e("router", "frontier", "inference", condition="input_tokens>=3000", weight=1),
        _e("research", "search", "tool_call"), _e("research", "vdb", "tool_call"), _e("analysis", "vdb", "tool_call"),
    ]
    return _auto({"name": "Supervisor multi-agent system", "description": "Supervisor plans, three agents work in "
                  "parallel, model router chooses small vs frontier models.", "nodes": nodes, "edges": edges,
                  "simulation": {"duration_s": 300, "workloads": [{"id": "tasks", "entry_node": "users",
                                 "pattern": {"type": "constant", "rps": 2},
                                 "ai": {"input_tokens": {"type": "lognormal", "mean": 1500, "cv": 0.5},
                                        "output_tokens": {"type": "lognormal", "mean": 400, "cv": 0.5}}}]}})


def self_hosted_llm() -> dict[str, Any]:
    nodes = [
        _n("apps", "client", "LLM API clients", rps=20, ai_requests=True),
        _n("gw", "inference_gateway", "Inference Gateway"),
        _n("gpu1", "gpu_server", "H100 node A", gpu_model="H100-SXM", gpu_count=8, model="llama-3.1-70b",
           tensor_parallel=4),
        _n("gpu2", "gpu_server", "H100 node B", gpu_model="H100-SXM", gpu_count=8, model="llama-3.1-70b",
           tensor_parallel=4),
    ]
    edges = [_e("apps", "gw", "inference"), _e("gw", "gpu1", "inference"), _e("gw", "gpu2", "inference")]
    return _auto({"name": "Self-hosted Llama 70B serving", "description": "Two 8xH100 nodes, TP=4 (4 replicas), "
                  "continuous batching behind an inference gateway.", "nodes": nodes, "edges": edges,
                  "simulation": {"duration_s": 120, "workloads": [{"id": "inference", "entry_node": "apps",
                                 "pattern": {"type": "ramp", "rps": 2, "peak_rps": 24},
                                 "ai": {"input_tokens": {"type": "lognormal", "mean": 2000, "cv": 0.6},
                                        "output_tokens": {"type": "lognormal", "mean": 300, "cv": 0.5}}}]}})


def ai_datacenter() -> dict[str, Any]:
    nodes = [
        _n("region", "datacenter_region", "Mumbai DC", region="mumbai", deployment="owned"),
        _n("rack1", "gpu_rack", "GPU Rack 1", parent="region"),
        _n("rack2", "gpu_rack", "GPU Rack 2", parent="region"),
        _n("pdu", "pdu", "PDU", parent="region", capacity_kw=100),
        _n("ups", "ups", "UPS", parent="region"),
        _n("cooling", "cooling_system", "Liquid Cooling", parent="region", cooling_type="direct_liquid", cop=6),
        _n("ib", "infiniband", "InfiniBand Fabric", parent="region"),
        _n("train", "training_workload", "Pretraining job", parent="region", gpu_count=32, hosting="self_hosted"),
        _n("clients", "client", "Product traffic", rps=30, ai_requests=True),
        _n("gw", "inference_gateway", "Inference Gateway", parent="region"),
        _n("serve", "gpu_server", "Serving node", parent="rack1", gpu_count=8, model="llama-3.1-70b",
           tensor_parallel=2, precision="fp8", hosting="self_hosted"),
    ]
    edges = [_e("clients", "gw", "inference"), _e("gw", "serve", "inference")]
    return _auto({"name": "AI data centre (owned)", "description": "Owned GPU capacity in Mumbai: racks, power, "
                  "cooling, training and serving. Use with Data-centre Economics.", "nodes": nodes, "edges": edges})


TEMPLATES = {
    "first_experiment": first_experiment,
    "cached_web_app": cached_web_app,
    "rag_chatbot": rag_chatbot,
    "multi_agent": multi_agent,
    "self_hosted_llm": self_hosted_llm,
    "ai_datacenter": ai_datacenter,
}


def get_template(name: str) -> dict[str, Any]:
    return copy.deepcopy(TEMPLATES[name]())


def list_templates() -> list[dict[str, Any]]:
    out = []
    for k, f in TEMPLATES.items():
        t = f()
        out.append({"id": k, "name": t["name"], "description": t.get("description", ""),
                    "components": len(t["nodes"])})
    return out
