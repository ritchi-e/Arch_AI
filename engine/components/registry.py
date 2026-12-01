"""Component plugin registry.

Plugins register a ``ComponentModel`` subclass under a type name. Variants of a
model (e.g. MySQL as a database, a microservice as a service) are registered
with different metadata and configuration defaults, so the simulator core never
needs to know about specific component types.
"""
from __future__ import annotations

from typing import Any

from engine.agents.workflow import AgentModel, OrchestratorModel
from engine.components import ai, infrastructure as infra, traditional as trad
from engine.components.base import ComponentModel
from engine.graph.models import Distribution

_REGISTRY: dict[str, type[ComponentModel]] = {}

CATEGORIES = {
    "traditional": "Traditional infrastructure",
    "ai": "AI infrastructure",
    "compute": "Compute",
    "network": "Network",
    "datacenter": "Data centre",
}


def register(cls: type[ComponentModel]) -> type[ComponentModel]:
    if not cls.type:
        raise ValueError("component plugin must define a type")
    _REGISTRY[cls.type] = cls
    return cls


def variant(base: type[ComponentModel], type_: str, label: str, description: str, *, category: str | None = None,
            icon: str | None = None, defaults: dict[str, Any] | None = None,
            incoming: set[str] | None = None, default_edge: str | None = None) -> type[ComponentModel]:
    attrs: dict[str, Any] = {
        "type": type_, "label": label, "description": description,
        "category": category or base.category, "icon": icon or base.icon,
        "defaults": {**base.defaults, **(defaults or {})},
    }
    if incoming is not None:
        attrs["incoming"] = incoming
    if default_edge:
        attrs["default_incoming_edge"] = default_edge
    cls = type(f"{type_.title().replace('_', '')}Model", (base,), attrs)
    return register(cls)


def get(type_: str) -> type[ComponentModel]:
    if type_ not in _REGISTRY:
        raise KeyError(f"unknown component type '{type_}'")
    return _REGISTRY[type_]


def has(type_: str) -> bool:
    return type_ in _REGISTRY


def all_types() -> dict[str, type[ComponentModel]]:
    return dict(_REGISTRY)


def catalog() -> list[dict[str, Any]]:
    return [cls.describe() for cls in _REGISTRY.values()]


def _ln(m: float, cv: float = 0.5) -> dict:
    return Distribution.lognormal(m, cv).model_dump()


def _c(v: float) -> dict:
    return Distribution.const(v).model_dump()


# ---------------------------------------------------------------------------
# Built-in plugins
# ---------------------------------------------------------------------------
for _cls in (trad.ClientModel, trad.ServiceModel, trad.LoadBalancerModel, trad.DatabaseModel, trad.CacheModel,
             trad.QueueModel, trad.RabbitModel, trad.CDNModel, trad.ObjectStorageModel, trad.ServerlessModel,
             ai.GPUServerModel, ai.LLMModel, ai.MultimodalLLMModel, ai.EmbeddingModel, ai.VectorDBModel,
             ai.ModelRouterModel, ai.InferenceGatewayModel, ai.RAGPipelineModel, AgentModel, OrchestratorModel,
             infra.RegionModel, infra.ZoneModel, infra.KubernetesClusterModel, infra.PrivateNetworkModel,
             infra.ServerRackModel, infra.GPURackModel, infra.StorageRackModel, infra.NetworkRackModel,
             infra.PDUModel, infra.UPSModel, infra.CoolingModel, infra.InfiniBandModel, infra.NICModel,
             infra.TrainingWorkloadModel):
    register(_cls)

S = trad.ServiceModel
_PASS = {"blocking_io": False, "routing": "one", "workers_per_replica": 100_000, "max_queue": 100_000}

# Traditional
variant(S, "dns", "DNS", "Name resolution (cached); adds a small lookup latency.", icon="at-sign",
        defaults={**_PASS, "service_time_ms": _ln(1.0, 0.8), "instance_type": "general-2vcpu", "replicas": 2})
variant(S, "api_gateway", "API Gateway", "Authentication, rate limiting and routing to backend services.",
        icon="door-open", defaults={**_PASS, "workers_per_replica": 5000, "service_time_ms": _ln(1.5, 0.4),
                                    "instance_type": "gateway-standard", "replicas": 2})
variant(S, "reverse_proxy", "Reverse Proxy", "TLS termination and proxying (nginx/envoy).", icon="shuffle",
        defaults={**_PASS, "workers_per_replica": 10_000, "service_time_ms": _ln(0.4, 0.4),
                  "instance_type": "general-2vcpu", "replicas": 2})
variant(S, "microservice", "Microservice", "Independently deployed service with its own worker pool.",
        icon="package", defaults={"service_time_ms": _ln(8), "replicas": 2})
variant(trad.DatabaseModel, "sql_database", "SQL Database", "Generic relational database (MySQL, SQL Server...).",
        defaults={"engine": "mysql"})
variant(trad.DatabaseModel, "nosql_database", "NoSQL Database", "Key-value / document store with high connection limits.",
        icon="layers", defaults={"engine": "nosql", "max_connections": 2000, "read_query_ms": _ln(2, 0.5),
                                 "write_query_ms": _ln(3, 0.5), "contention_factor": 0.1})
variant(S, "search_engine", "Search Engine", "Full-text search cluster (Elasticsearch/OpenSearch).", icon="search",
        defaults={"service_time_ms": _ln(25, 0.6), "workers_per_replica": 32, "instance_type": "search-8vcpu",
                  "replicas": 3, "routing": "none"},
        incoming={"http", "rpc", "database_query", "tool_call"}, default_edge="database_query")
variant(S, "distributed_file_system", "Distributed File System", "HDFS/Ceph-style file storage.", icon="folder-tree",
        defaults={"service_time_ms": _ln(12, 0.6), "workers_per_replica": 64, "replicas": 3, "routing": "none"},
        incoming={"storage_access", "data_transfer", "http"}, default_edge="storage_access")

# AI services
variant(S, "reranker", "Reranker", "Cross-encoder reranking of retrieved candidates.", category="ai", icon="list-ordered",
        defaults={"service_time_ms": _ln(35, 0.4), "workers_per_replica": 16, "routing": "none"},
        incoming={"inference", "http", "rpc", "tool_call"}, default_edge="inference")
variant(S, "guardrail_service", "Guardrail Service", "Safety / policy classification of inputs and outputs.",
        category="ai", icon="shield-check", defaults={"service_time_ms": _ln(25, 0.4), "workers_per_replica": 32})
variant(S, "evaluation_service", "Evaluation Service", "Online evaluation / LLM-as-judge scoring.", category="ai",
        icon="clipboard-check", defaults={"service_time_ms": _ln(40, 0.5), "workers_per_replica": 16})
variant(S, "model_registry", "Model Registry", "Model artefact metadata and download service.", category="ai",
        icon="book", defaults={"service_time_ms": _ln(15, 0.5), "routing": "none"})
variant(ai.GPUServerModel, "inference_server", "Inference Server (vLLM)",
        "Model server process (e.g. vLLM) on GPUs; same model as GPU server.", icon="server-cog")

# Compute
variant(S, "cpu_instance", "CPU Instance", "General-purpose VM running a workload.", category="compute",
        icon="cpu", defaults={"instance_type": "compute-16vcpu", "workers_per_replica": 32})
variant(S, "memory_instance", "Memory Instance", "Memory-optimised VM.", category="compute", icon="memory-stick",
        defaults={"instance_type": "memory-16vcpu-128gb", "workers_per_replica": 32})
variant(ai.GPUServerModel, "gpu_instance", "GPU Instance", "Cloud GPU VM serving a model.", category="compute",
        defaults={"gpu_count": 1, "tensor_parallel": 1, "model": "llama-3.1-8b", "gpu_model": "L40S"})
variant(S, "container", "Container", "Containerised service instance.", category="compute", icon="container",
        defaults={"instance_type": "general-2vcpu", "workers_per_replica": 8})
variant(S, "virtual_machine", "Virtual Machine", "Virtual machine running a service.", category="compute",
        icon="monitor", defaults={"instance_type": "general-8vcpu", "workers_per_replica": 32})
variant(S, "distributed_workers", "Distributed Workers", "Background worker pool (queue consumers, batch jobs).",
        category="compute", icon="users-round",
        defaults={"replicas": 4, "workers_per_replica": 4, "service_time_ms": _ln(200, 0.6),
                  "instance_type": "general-4vcpu"})

# Network
variant(S, "network_switch", "Network Switch", "L2/L3 switching hop.", category="network", icon="network",
        defaults={**_PASS, "service_time_ms": _c(0.005), "instance_type": "general-2vcpu", "replicas": 2})
variant(S, "router", "Router", "Routing hop between networks.", category="network", icon="router",
        defaults={**_PASS, "service_time_ms": _c(0.02), "replicas": 2})
variant(S, "firewall", "Firewall", "Stateful inspection; adds per-request inspection latency.", category="network",
        icon="flame", defaults={**_PASS, "service_time_ms": _ln(0.15, 0.3), "workers_per_replica": 50_000,
                                "replicas": 2})
variant(S, "inter_region_link", "Inter-region Link", "WAN link between regions (propagation latency).",
        category="network", icon="globe-2", defaults={**_PASS, "service_time_ms": _c(35), "replicas": 1})
variant(trad.LoadBalancerModel, "load_balancing_network", "Network Load Balancer", "L4 load balancing fabric.",
        category="network", defaults={"processing_ms": _c(0.05), "max_connections": 1_000_000})
