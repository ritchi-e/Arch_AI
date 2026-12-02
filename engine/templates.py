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


def llm_platform() -> dict[str, Any]:
    nodes = [
        _n("apps", "client", "Product traffic", rps=60, ai_requests=True),
        _n("waf", "waf", "WAF"),
        _n("gw", "api_gateway", "API Gateway"),
        _n("rl", "rate_limiter", "Tenant rate limiter", rate_per_s=120, burst=60),
        _n("svc", "app_server", "LLM Gateway Service", replicas=3, blocking_io=False, workers_per_replica=1000,
           service_time_ms={"type": "lognormal", "mean": 3, "cv": 0.4}),
        _n("pii", "pii_redaction", "PII Redaction", replicas=2),
        _n("cache", "semantic_cache", "Semantic Cache", hit_ratio=0.25),
        _n("router", "model_router", "Model Router"),
        _n("oss", "llm", "gpt-oss-120b (self-hosted)", model="gpt-oss-120b"),
        _n("gpus", "gpu_server", "H100 pool", gpu_model="H100-SXM", gpu_count=4, model="gpt-oss-120b",
           tensor_parallel=1, precision="int4", prefix_cache_hit_ratio=0.4),
        _n("frontier", "llm", "Frontier API", model="hosted-frontier"),
        _n("guard", "guardrail_service", "Output guardrails", replicas=2),
        _n("events", "kafka", "Usage events"),
        _n("monitor", "model_monitoring", "Model monitoring"),
    ]
    edges = [
        _e("apps", "waf", "http"), _e("waf", "gw", "http"), _e("gw", "rl", "http"), _e("rl", "svc", "http"),
        _e("svc", "pii", "http", order=0), _e("svc", "cache", "inference", order=1, timeout_ms=60000),
        _e("svc", "guard", "http", order=2), _e("svc", "events", "message_publish", order=3),
        _e("cache", "router", "inference"),
        _e("router", "oss", "inference", condition="input_tokens<4000"),
        _e("router", "frontier", "inference", condition="input_tokens>=4000"),
        _e("oss", "gpus", "inference"), _e("events", "monitor", "message_consume"),
    ]
    return _auto({"name": "Enterprise LLM platform", "description": "WAF, rate limiting, PII redaction, semantic "
                  "cache and a router that keeps short prompts on self-hosted gpt-oss and sends long ones to a "
                  "frontier API; usage streams to model monitoring.", "nodes": nodes, "edges": edges,
                  "simulation": {"duration_s": 180, "workloads": [{"id": "llm", "entry_node": "apps",
                                 "pattern": {"type": "ramp", "rps": 20, "peak_rps": 140},
                                 "ai": {"input_tokens": {"type": "lognormal", "mean": 2500, "cv": 0.8},
                                        "output_tokens": {"type": "lognormal", "mean": 350, "cv": 0.5}}}]}})


def event_driven_commerce() -> dict[str, Any]:
    nodes = [
        _n("shoppers", "client", "Shoppers", rps=800),
        _n("glb", "global_load_balancer", "Global LB"),
        _n("bff", "graphql_gateway", "Storefront BFF", replicas=3),
        _n("catalog", "microservice", "Catalog", replicas=4),
        _n("mc", "memcached", "Catalog cache", hit_ratio=0.9),
        _n("docs", "mongodb", "Product documents"),
        _n("cart", "microservice", "Cart", replicas=3),
        _n("kv", "dynamodb", "Cart store"),
        _n("orders", "microservice", "Orders", replicas=3),
        _n("pool", "connection_pooler", "PgBouncer", workers_per_replica=80),
        _n("pg", "postgres", "Orders DB", max_connections=100, read_replicas=1),
        _n("pay", "payment_gateway", "Payments"),
        _n("bus", "kafka", "Order events", partitions=24, consumers=6),
        _n("stream", "stream_processor", "Fraud & analytics stream"),
        _n("dw", "data_warehouse", "Warehouse"),
        _n("mail", "email_service", "Order emails", rate_limit_per_s=50),
        _n("etl", "etl_pipeline", "Nightly ETL", interval_s=120, items_per_run={"type": "constant", "mean": 2000}),
    ]
    edges = [
        _e("shoppers", "glb", "http"), _e("glb", "bff", "http"),
        _e("bff", "catalog", "rpc"), _e("bff", "cart", "rpc"), _e("bff", "orders", "rpc", condition="write"),
        _e("catalog", "mc", "cache_access"), _e("catalog", "docs", "database_query"),
        _e("cart", "kv", "database_query"),
        _e("orders", "pool", "database_query", order=0), _e("pool", "pg", "database_query"),
        _e("orders", "pay", "http", order=1, timeout_ms=3000, retries=1),
        _e("orders", "bus", "message_publish", order=2),
        _e("bus", "stream", "message_consume"), _e("bus", "mail", "message_consume"),
        _e("stream", "dw", "database_query"), _e("etl", "dw", "database_query"),
    ]
    return _auto({"name": "Event-driven commerce", "description": "Global LB and a GraphQL BFF fanning out to "
                  "catalog, cart and orders; PgBouncer protects Postgres; order events feed a stream processor, "
                  "emails and a warehouse also loaded by a scheduled ETL.", "nodes": nodes, "edges": edges,
                  "simulation": {"duration_s": 180, "workloads": [{"id": "shop", "entry_node": "shoppers",
                                 "read_ratio": 0.9, "pattern": {"type": "spike", "rps": 600, "peak_rps": 2400,
                                                                "start_s": 60, "duration_s": 30}}]}})


def voice_agent() -> dict[str, Any]:
    nodes = [
        _n("callers", "client", "Callers", rps=5, ai_requests=True),
        _n("rt", "websocket_gateway", "Realtime gateway"),
        _n("session", "app_server", "Voice session service", replicas=2, blocking_io=False,
           workers_per_replica=500, routing="sequential"),
        _n("asr", "speech_to_text", "Speech-to-text", replicas=2),
        _n("agent", "ai_agent", "Support agent", model_calls={"type": "constant", "mean": 2},
           output_tokens={"type": "lognormal", "mean": 120, "cv": 0.4}),
        _n("llm", "llm", "Llama 3.3 70B", model="llama-3.3-70b"),
        _n("gpus", "gpu_server", "H200 node", gpu_model="H200-SXM", gpu_count=8, model="llama-3.3-70b",
           tensor_parallel=2, precision="fp8", speculative_decoding={"enabled": True}),
        _n("mcp", "mcp_server", "CRM tools (MCP)"),
        _n("crm", "postgres", "CRM database"),
        _n("tts", "text_to_speech", "Text-to-speech", replicas=2),
        _n("review", "human_review", "Escalation desk", review_fraction=0.02, reviewers=5),
    ]
    edges = [
        _e("callers", "rt", "http"), _e("rt", "session", "http"),
        _e("session", "asr", "inference", order=0), _e("session", "agent", "agent_handoff", order=1),
        _e("session", "tts", "inference", order=2), _e("session", "review", "http", order=3),
        _e("agent", "llm", "inference"), _e("llm", "gpus", "inference"),
        _e("agent", "mcp", "tool_call"), _e("mcp", "crm", "database_query"),
    ]
    return _auto({"name": "Voice AI agent", "description": "Realtime speech pipeline: ASR, a tool-using agent on "
                  "self-hosted Llama 3.3 with speculative decoding, MCP tools, TTS and a human escalation desk.",
                  "nodes": nodes, "edges": edges,
                  "simulation": {"duration_s": 300, "workloads": [{"id": "calls", "entry_node": "callers",
                                 "pattern": {"type": "periodic", "rps": 5, "peak_rps": 12, "period_s": 120},
                                 "ai": {"input_tokens": {"type": "lognormal", "mean": 900, "cv": 0.4},
                                        "output_tokens": {"type": "lognormal", "mean": 120, "cv": 0.4}}}]}})


def ai_factory() -> dict[str, Any]:
    nodes = [
        _n("region", "datacenter_region", "AI factory", region="us-west", deployment="owned"),
        _n("rack", "gpu_rack", "NVL72 rack", parent="region"),
        _n("nvl", "gb200_nvl72", "GB200 NVL72 (DeepSeek-V3)", parent="rack", hosting="self_hosted",
           prefix_cache_hit_ratio=0.3),
        _n("nvlink", "nvlink_switch", "NVLink switch trays", parent="rack"),
        _n("fabric", "roce_fabric", "RoCE scale-out fabric", parent="region"),
        _n("train", "hpc_cluster", "Training cluster", parent="region", gpu_model="B200", gpu_count=512,
           hosting="self_hosted"),
        _n("cool", "liquid_cooling", "Direct liquid cooling", parent="region"),
        _n("tx", "transformer", "Substation transformer", parent="region"),
        _n("ups", "ups", "UPS", parent="region", capacity_kw=2000),
        _n("pdu", "pdu", "Rack PDUs", parent="region", capacity_kw=150),
        _n("gen", "generator", "Backup generators", parent="region"),
        _n("bess", "battery_storage", "Battery storage", parent="region"),
        _n("ppa", "renewable_supply", "Wind PPA", parent="region", source="ppa", share_of_energy=0.6),
        _n("users", "client", "API customers", rps=40, ai_requests=True),
        _n("gw", "inference_gateway", "Inference gateway", parent="region"),
        _n("llm", "llm", "DeepSeek-V3", model="deepseek-v3", parent="region"),
    ]
    edges = [_e("users", "gw", "inference"), _e("gw", "llm", "inference"), _e("llm", "nvl", "inference")]
    return _auto({"name": "Blackwell AI factory", "description": "Owned GB200 NVL72 serving DeepSeek-V3 next to a "
                  "B200 training cluster, with liquid cooling, substation, UPS, generators, batteries and a wind "
                  "PPA. Use with Data-centre Economics.", "nodes": nodes, "edges": edges,
                  "simulation": {"duration_s": 120, "workloads": [{"id": "api", "entry_node": "users",
                                 "pattern": {"type": "constant", "rps": 40},
                                 "ai": {"input_tokens": {"type": "lognormal", "mean": 3000, "cv": 0.7},
                                        "output_tokens": {"type": "lognormal", "mean": 600, "cv": 0.6}}}]}})


TEMPLATES = {
    "first_experiment": first_experiment,
    "cached_web_app": cached_web_app,
    "rag_chatbot": rag_chatbot,
    "multi_agent": multi_agent,
    "self_hosted_llm": self_hosted_llm,
    "ai_datacenter": ai_datacenter,
    "llm_platform": llm_platform,
    "event_driven_commerce": event_driven_commerce,
    "voice_agent": voice_agent,
    "ai_factory": ai_factory,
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
