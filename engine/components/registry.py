"""Component plugin registry.

Plugins register a ``ComponentModel`` subclass under a type name. Variants of a
model (e.g. MySQL as a database, a microservice as a service) are registered
with different metadata and configuration defaults, so the simulator core never
needs to know about specific component types.
"""
from __future__ import annotations

from typing import Any

from engine.agents.workflow import AgentModel, OrchestratorModel
from engine.components import ai, extended as ext, infrastructure as infra, traditional as trad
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
            incoming: set[str] | None = None, default_edge: str | None = None, group: str | None = None,
            behaviour: dict[str, Any] | None = None) -> type[ComponentModel]:
    attrs: dict[str, Any] = {
        "type": type_, "label": label, "description": description,
        "category": category or base.category, "icon": icon or base.icon,
        "defaults": {**base.defaults, **(defaults or {})},
        "base_type": base.kind(),
        "group": group if group is not None else base.group,
    }
    if behaviour:
        attrs["default_behaviour"] = {**base.default_behaviour, **behaviour}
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


def kind_of(type_: str) -> str:
    """Core model type a component type behaves as (variants map to their base); unknown types map to themselves."""
    return _REGISTRY[type_].kind() if type_ in _REGISTRY else type_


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
             infra.TrainingWorkloadModel, infra.TransformerModel, infra.GeneratorModel,
             infra.BatteryStorageModel, infra.RenewableSupplyModel,
             ext.RateLimiterModel, ext.SemanticCacheModel, ext.ExternalAPIModel, ext.ScheduledJobModel,
             ext.HumanReviewModel, ext.MediaModelModel):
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


# ---------------------------------------------------------------------------
# Extended catalogue
#
# Variants reuse a core behaviour model with defaults that reflect the product's
# typical characteristics. Defaults are planning reference points, not vendor
# benchmarks: tune them (or replace them with measurements) for your workload.
# ---------------------------------------------------------------------------
DB = trad.DatabaseModel
Q = trad.QueueModel
EXT = ext.ExternalAPIModel
JOB = ext.ScheduledJobModel
MEDIA = ext.MediaModelModel
GPU = ai.GPUServerModel
NET_GEAR = infra.InfiniBandModel

# -- Traditional: edge & API -------------------------------------------------
variant(S, "waf", "Web Application Firewall", "L7 request inspection (OWASP rules, bot filtering).",
        icon="shield", group="Edge & API",
        defaults={**_PASS, "service_time_ms": _ln(0.6, 0.4), "instance_type": "gateway-standard", "replicas": 2})
variant(trad.LoadBalancerModel, "global_load_balancer", "Global Load Balancer",
        "Anycast / GSLB routing users to the nearest healthy region.", icon="globe", group="Edge & API",
        defaults={"processing_ms": _c(0.5), "max_connections": 5_000_000, "replicas": 3})
variant(S, "graphql_gateway", "GraphQL / BFF Gateway",
        "Backend-for-frontend that fans out to several services in parallel and merges the results.",
        icon="git-branch", group="Edge & API",
        defaults={"service_time_ms": _ln(3, 0.4), "workers_per_replica": 2000, "routing": "parallel",
                  "blocking_io": False, "replicas": 2})
variant(S, "websocket_gateway", "Realtime / WebSocket Gateway",
        "Long-lived connections for push updates, chat and collaboration.", icon="radio", group="Edge & API",
        defaults={**_PASS, "workers_per_replica": 50_000, "service_time_ms": _ln(0.8, 0.4), "replicas": 2})
variant(S, "identity_provider", "Identity Provider",
        "OAuth2 / OIDC token issuing and validation (Auth0, Keycloak, Cognito).", icon="key", group="Edge & API",
        defaults={"service_time_ms": _ln(15, 0.5), "workers_per_replica": 200, "routing": "none", "replicas": 2})

# -- Traditional: data ---------------------------------------------------------
variant(trad.CacheModel, "memcached", "Memcached", "Multi-threaded in-memory key-value cache.", group="Caching",
        defaults={"op_latency_ms": _ln(0.2, 0.4)})
variant(DB, "mongodb", "MongoDB", "Document database with flexible schemas.", icon="layers", group="Databases",
        defaults={"engine": "mongodb", "max_connections": 500, "read_query_ms": _ln(2.5, 0.6),
                  "write_query_ms": _ln(4, 0.6), "contention_factor": 0.15})
variant(DB, "cassandra", "Cassandra / ScyllaDB", "Wide-column store optimised for high write throughput.",
        icon="layers", group="Databases",
        defaults={"engine": "cassandra", "max_connections": 2000, "read_query_ms": _ln(4, 0.6),
                  "write_query_ms": _ln(1.2, 0.5), "contention_factor": 0.05, "instance_type": "db-16vcpu"})
variant(DB, "dynamodb", "DynamoDB / Managed KV", "Serverless key-value database with single-digit ms latency.",
        icon="layers", group="Databases",
        defaults={"engine": "dynamodb", "max_connections": 10_000, "read_query_ms": _ln(3, 0.4),
                  "write_query_ms": _ln(5, 0.4), "contention_factor": 0.0})
variant(DB, "distributed_sql", "Distributed SQL", "Spanner / CockroachDB / YugabyteDB: consensus-replicated SQL.",
        group="Databases",
        defaults={"engine": "distributed_sql", "max_connections": 1000, "read_query_ms": _ln(5, 0.5),
                  "write_query_ms": _ln(15, 0.5), "contention_factor": 0.15, "instance_type": "db-16vcpu"})
variant(DB, "data_warehouse", "Data Warehouse", "Columnar analytics (Snowflake, BigQuery, ClickHouse, Redshift).",
        icon="table", group="Analytics",
        defaults={"engine": "warehouse", "max_connections": 16, "read_query_ms": _ln(800, 1.0),
                  "write_query_ms": _ln(200, 0.8), "contention_factor": 0.5, "instance_type": "db-16vcpu",
                  "storage_gb": 5000})
variant(DB, "time_series_db", "Time-series Database", "InfluxDB / TimescaleDB / Prometheus TSDB.",
        icon="activity", group="Databases",
        defaults={"engine": "tsdb", "max_connections": 500, "read_query_ms": _ln(20, 0.8),
                  "write_query_ms": _ln(1, 0.5), "contention_factor": 0.1})
variant(DB, "graph_database", "Graph Database", "Neo4j / Neptune: relationship traversals.", icon="share-2",
        group="Databases",
        defaults={"engine": "graph", "max_connections": 200, "read_query_ms": _ln(8, 0.8),
                  "write_query_ms": _ln(12, 0.6), "contention_factor": 0.2})
variant(S, "connection_pooler", "Connection Pooler", "PgBouncer / RDS Proxy: caps database connections; excess "
        "queries queue at the pooler instead of overloading the database.", icon="filter", group="Databases",
        defaults={"service_time_ms": _c(0.05), "workers_per_replica": 50, "routing": "one", "blocking_io": True,
                  "max_queue": 10_000, "instance_type": "general-2vcpu"},
        incoming={"database_query"}, default_edge="database_query")
variant(S, "block_storage", "Block Storage", "Network block volume (EBS, Persistent Disk) with IOPS limits.",
        icon="hard-drive", group="Storage",
        defaults={"service_time_ms": _ln(1, 0.5), "workers_per_replica": 3000, "routing": "none",
                  "blocking_io": False, "instance_type": "general-2vcpu"},
        incoming={"storage_access", "data_transfer"}, default_edge="storage_access")
variant(trad.ObjectStorageModel, "data_lake", "Data Lake", "Object storage with an open table format "
        "(Iceberg / Delta / Hudi) for analytics and ML.", icon="archive", group="Analytics")

# -- Traditional: messaging & streaming ---------------------------------------
variant(Q, "pulsar", "Apache Pulsar", "Multi-tenant pub/sub with tiered storage.", group="Messaging",
        defaults={"publish_latency_ms": _ln(4, 0.5)})
variant(Q, "nats", "NATS JetStream", "Lightweight, low-latency messaging.", group="Messaging",
        defaults={"publish_latency_ms": _ln(0.6, 0.5), "partitions": 1, "brokers": 3})
variant(Q, "sqs", "Managed Queue (SQS)", "Fully managed message queue; higher publish latency, no brokers to run.",
        group="Messaging", defaults={"publish_latency_ms": _ln(15, 0.5), "partitions": 1})
variant(Q, "pubsub", "Pub/Sub Topic (SNS)", "Fan-out topic: every subscriber receives every message.",
        group="Messaging", defaults={"publish_latency_ms": _ln(12, 0.5)})
variant(Q, "kinesis", "Event Stream (Kinesis)", "Managed sharded event stream.", group="Messaging",
        defaults={"publish_latency_ms": _ln(10, 0.5), "partitions": 8})
variant(Q, "event_bus", "Event Bus", "Rule-based event routing (EventBridge, Eventarc).", group="Messaging",
        defaults={"publish_latency_ms": _ln(20, 0.5), "partitions": 1})

# -- Traditional: processing ---------------------------------------------------
variant(S, "stream_processor", "Stream Processor", "Flink / Kafka Streams / Spark Streaming: stateful event "
        "processing consuming from a log.", icon="workflow", group="Processing",
        defaults={"service_time_ms": _ln(5, 0.6), "workers_per_replica": 8, "replicas": 4,
                  "instance_type": "compute-16vcpu"}, default_edge="message_consume")
variant(S, "batch_processor", "Batch Processor (Spark)", "Distributed batch compute for large data jobs.",
        icon="boxes", group="Processing",
        defaults={"service_time_ms": _ln(2000, 0.7), "workers_per_replica": 8, "replicas": 4,
                  "instance_type": "memory-16vcpu-128gb"})
variant(S, "workflow_engine", "Workflow Engine", "Durable workflows (Temporal, Step Functions, Airflow).",
        icon="workflow", group="Processing",
        defaults={"service_time_ms": _ln(10, 0.5), "workers_per_replica": 500, "routing": "sequential",
                  "blocking_io": False})
JOB.group = "Batch & scheduling"
variant(JOB, "etl_pipeline", "ETL Pipeline", "Scheduled extract-transform-load into a warehouse or lake.",
        icon="workflow", category="traditional", group="Processing",
        defaults={"interval_s": 300, "items_per_run": _c(5000), "parallelism": 32, "operation": "write"})

# -- Traditional: third-party services ----------------------------------------
EXT.group = "Third-party services"
variant(EXT, "payment_gateway", "Payment Gateway", "Card payments provider (Stripe, Adyen).", icon="credit-card",
        defaults={"provider": "payments", "latency_ms": _ln(350, 0.5), "rate_limit_per_s": 100,
                  "concurrency_limit": 200})
variant(EXT, "email_service", "Email Service", "Transactional email (SES, SendGrid).", icon="mail",
        defaults={"provider": "email", "latency_ms": _ln(200, 0.5), "rate_limit_per_s": 14,
                  "price_per_1k_calls": 0.10})
variant(EXT, "sms_gateway", "SMS / Push Gateway", "SMS and push notifications (Twilio, FCM, APNs).", icon="mail",
        defaults={"provider": "sms", "latency_ms": _ln(300, 0.6), "rate_limit_per_s": 30,
                  "price_per_1k_calls": 7.9})

# -- Traditional: platform services -------------------------------------------
variant(S, "feature_flags", "Feature Flags / Config", "Runtime configuration and feature flag evaluation.",
        icon="flag", group="Platform services",
        defaults={**_PASS, "routing": "none", "service_time_ms": _ln(0.5, 0.5), "replicas": 2})
variant(S, "secrets_manager", "Secrets Manager", "Secret storage and retrieval (Vault, Secrets Manager).",
        icon="key", group="Platform services",
        defaults={"service_time_ms": _ln(10, 0.5), "workers_per_replica": 200, "routing": "none"})
variant(S, "observability_pipeline", "Observability Pipeline", "Log, metric and trace ingestion "
        "(OpenTelemetry Collector, Vector, Fluent Bit).", icon="activity", group="Platform services",
        defaults={"service_time_ms": _ln(2, 0.5), "workers_per_replica": 1000, "routing": "none",
                  "blocking_io": False}, default_edge="message_consume")

# -- AI: LLM serving ------------------------------------------------------------
ext.SemanticCacheModel.group = "LLM serving"
ext.HumanReviewModel.group = "Agents & tools"
MEDIA.group = "Multimodal & ML models"

# -- AI: agents & tools ---------------------------------------------------------
variant(S, "mcp_server", "MCP Tool Server", "Model Context Protocol server exposing tools and data to agents.",
        category="ai", icon="wrench", group="Agents & tools",
        defaults={"service_time_ms": _ln(30, 0.6), "workers_per_replica": 64, "routing": "one"},
        incoming={"tool_call", "http", "rpc"}, default_edge="tool_call")
variant(trad.ServerlessModel, "code_sandbox", "Code Execution Sandbox", "Isolated sandbox (Firecracker / gVisor) "
        "where agents run generated code; cold starts dominate short executions.", category="ai", icon="terminal",
        group="Agents & tools",
        defaults={"execution_ms": _ln(1500, 0.8), "cold_start_ms": _ln(900, 0.4), "keep_alive_s": 120,
                  "memory_mb": 2048, "max_concurrency": 200},
        incoming={"tool_call", "http", "rpc"}, default_edge="tool_call")
variant(S, "browser_tool", "Browser Automation Tool", "Headless browser sessions for agents (page loads, clicks).",
        category="ai", icon="monitor", group="Agents & tools",
        defaults={"service_time_ms": _ln(4000, 0.6), "workers_per_replica": 4, "replicas": 4, "routing": "none",
                  "instance_type": "compute-16vcpu"},
        incoming={"tool_call", "http", "rpc"}, default_edge="tool_call")
variant(EXT, "web_search_api", "Web Search API", "Search provider used as an agent tool.", category="ai",
        icon="search", group="Agents & tools",
        defaults={"provider": "search", "latency_ms": _ln(600, 0.5), "rate_limit_per_s": 20,
                  "price_per_1k_calls": 5.0},
        incoming={"tool_call", "http", "rpc"}, default_edge="tool_call")
variant(ai.VectorDBModel, "agent_memory", "Agent Memory Store", "Long-term agent memory: episodic and semantic "
        "recall over past interactions.", icon="brain", group="Agents & tools",
        defaults={"vectors_millions": 2, "query_latency_ms": _ln(8, 0.5)})
variant(DB, "knowledge_graph", "Knowledge Graph", "Entity-relationship store for GraphRAG and agent reasoning.",
        category="ai", icon="share-2", group="Retrieval & data",
        defaults={"engine": "graph", "max_connections": 200, "read_query_ms": _ln(15, 0.8),
                  "write_query_ms": _ln(20, 0.6), "contention_factor": 0.2})

# -- AI: safety & quality -------------------------------------------------------
variant(S, "pii_redaction", "PII Redaction", "Detects and masks personal data before prompts leave your boundary.",
        category="ai", icon="eye-off", group="Safety & evaluation",
        defaults={"service_time_ms": _ln(8, 0.4), "workers_per_replica": 64, "routing": "one"})
variant(S, "model_monitoring", "Model Monitoring", "Drift, quality and cost monitoring of model traffic "
        "(consumes asynchronously).", category="ai", icon="activity", group="Safety & evaluation",
        defaults={"service_time_ms": _ln(20, 0.5), "workers_per_replica": 64, "routing": "none"},
        default_edge="message_consume")

# -- AI: retrieval & data -------------------------------------------------------
variant(trad.CacheModel, "feature_store", "Online Feature Store", "Low-latency feature serving for ML models "
        "(Feast, Tecton).", category="ai", icon="database", group="Retrieval & data",
        defaults={"op_latency_ms": _ln(2, 0.5), "hit_ratio": 1.0})
variant(JOB, "document_ingestion", "RAG Ingestion Pipeline", "Scheduled chunk → embed → upsert pipeline that keeps "
        "a vector index fresh (stages are the outgoing edges, in order).", category="ai", icon="workflow",
        group="Retrieval & data",
        defaults={"interval_s": 600, "items_per_run": _c(2000), "parallelism": 32, "operation": "ai",
                  "routing": "sequential", "input_tokens": _ln(512, 0.3), "output_tokens": _c(1)})

# -- AI: multimodal & ML models -------------------------------------------------
variant(MEDIA, "speech_to_text", "Speech-to-Text", "ASR (Whisper-class); cost scales with audio duration.",
        icon="mic", defaults={"model": "whisper-large-v3", "units": _ln(30, 0.6), "unit_name": "audio_seconds",
                              "ms_per_unit": 25, "gpu_model": "L4", "concurrency_per_replica": 4})
variant(MEDIA, "text_to_speech", "Text-to-Speech", "Neural TTS; cost scales with generated audio length.",
        icon="volume", defaults={"model": "tts", "units": _ln(12, 0.5), "unit_name": "audio_seconds",
                                 "ms_per_unit": 40, "gpu_model": "L4", "concurrency_per_replica": 4})
variant(MEDIA, "image_generation", "Image Generation", "Diffusion model (SDXL / Flux-class); one image per request.",
        icon="image", defaults={"model": "diffusion-xl", "units": _c(1), "unit_name": "images",
                                "base_ms": _ln(100, 0.3), "ms_per_unit": 3500, "gpu_model": "L40S",
                                "concurrency_per_replica": 1})
variant(MEDIA, "vision_model", "Vision / OCR Model", "Document understanding, OCR and detection; scales with pages.",
        icon="eye", defaults={"model": "vision-ocr", "units": _ln(2, 0.8), "unit_name": "pages", "ms_per_unit": 300,
                              "gpu_model": "L4", "concurrency_per_replica": 4})
variant(MEDIA, "ml_model_server", "ML Model Server", "Classical ML inference (XGBoost, scikit-learn, ONNX) on CPU.",
        icon="cpu", defaults={"model": "gbdt", "units": _c(1), "unit_name": "rows", "base_ms": _ln(3, 0.4),
                              "ms_per_unit": 0.5, "gpu_model": None, "gpus_per_replica": 0,
                              "concurrency_per_replica": 16})

# -- AI: batch & training -------------------------------------------------------
variant(JOB, "batch_inference_job", "Batch Inference Job", "Offline LLM processing of a backlog (classification, "
        "summarisation, evals) on a schedule; competes with online traffic for the same model.",
        category="ai", icon="boxes", group="Training & batch",
        defaults={"interval_s": 3600, "items_per_run": _c(20_000), "parallelism": 64, "operation": "ai",
                  "routing": "one"})
variant(infra.TrainingWorkloadModel, "fine_tuning_job", "Fine-tuning Job", "Supervised / LoRA fine-tuning: "
        "periodic GPU-hours on a smaller cluster.", group="Training & batch",
        defaults={"gpu_count": 8, "hours_per_day": 4, "utilisation": 0.8})

# -- Compute ---------------------------------------------------------------------
variant(S, "bare_metal_server", "Bare-metal Server", "Dedicated physical server (no hypervisor).", category="compute",
        icon="server", group="Servers & VMs", defaults={"instance_type": "compute-16vcpu", "workers_per_replica": 64})
variant(S, "spot_instance_pool", "Spot / Preemptible Pool", "Discounted capacity that the provider can reclaim; "
        "defaults to a preemption rate (Failure tab) with replacement delay.", category="compute", icon="zap",
        group="Servers & VMs", defaults={"instance_type": "compute-16vcpu", "workers_per_replica": 32, "replicas": 4},
        behaviour={"failure_rate_per_hour": 0.05, "mttr_s": 180})
variant(S, "edge_node", "Edge Compute Node", "Compute at the network edge, close to users or devices.",
        category="compute", icon="map", group="Servers & VMs",
        defaults={"instance_type": "general-4vcpu", "workers_per_replica": 32, "service_time_ms": _ln(5, 0.5)})
variant(S, "ray_cluster", "Ray Cluster", "Distributed Python compute (Ray tasks / actors / Serve).",
        category="compute", icon="users-round", group="Clusters",
        defaults={"replicas": 8, "workers_per_replica": 8, "service_time_ms": _ln(500, 0.6),
                  "instance_type": "compute-16vcpu"})
variant(infra.TrainingWorkloadModel, "hpc_cluster", "HPC / Slurm Cluster", "Batch-scheduled GPU cluster for "
        "training and research jobs.", category="compute", icon="boxes", group="Clusters",
        defaults={"gpu_count": 256, "hours_per_day": 20, "utilisation": 0.75})
variant(GPU, "tpu_pod", "TPU Slice", "Google Cloud TPU slice serving a model (XLA).", category="compute",
        icon="cpu", group="Accelerators",
        defaults={"gpu_model": "TPU-v5p", "gpu_count": 8, "tensor_parallel": 4, "model": "llama-3.1-70b"})
variant(GPU, "trainium_instance", "AWS Trainium Instance", "Trainium2 instance serving a model (Neuron SDK).",
        category="compute", icon="cpu", group="Accelerators",
        defaults={"gpu_model": "Trainium2", "gpu_count": 16, "tensor_parallel": 4, "model": "llama-3.1-70b"})
variant(GPU, "inferentia_instance", "AWS Inferentia Instance", "Inferentia2 instance for cost-efficient inference.",
        category="compute", icon="cpu", group="Accelerators",
        defaults={"gpu_model": "Inferentia2", "gpu_count": 12, "tensor_parallel": 1, "model": "llama-3.1-8b"})
variant(GPU, "gaudi_server", "Intel Gaudi Server", "8× Gaudi 3 accelerator server.", category="compute",
        icon="cpu", group="Accelerators",
        defaults={"gpu_model": "Gaudi3", "gpu_count": 8, "tensor_parallel": 4, "model": "llama-3.1-70b"})
variant(GPU, "gb200_nvl72", "NVIDIA GB200 NVL72", "Rack-scale system: 72 Blackwell GPUs in one NVLink domain.",
        category="compute", icon="cpu", group="Accelerators",
        defaults={"gpu_model": "GB200", "gpu_count": 72, "tensor_parallel": 8, "model": "deepseek-v3",
                  "precision": "fp8", "kv_cache_dtype": "fp8", "cpu_cores": 2592, "ram_gb": 17_280,
                  "network_bandwidth_gbps": 3200})

# -- Network ---------------------------------------------------------------------
variant(S, "service_mesh", "Service Mesh Sidecar", "Envoy / Istio / Linkerd proxy: mTLS, retries, telemetry.",
        category="network", icon="network", group="Routing & security",
        defaults={**_PASS, "service_time_ms": _ln(0.3, 0.4), "replicas": 2})
variant(S, "nat_gateway", "NAT Gateway", "Outbound internet access for private subnets.", category="network",
        icon="router", group="Connectivity",
        defaults={**_PASS, "service_time_ms": _c(0.2), "replicas": 1, "instance_type": "gateway-standard"})
variant(S, "vpn_gateway", "VPN Gateway", "Encrypted site-to-site or client VPN tunnel.", category="network",
        icon="lock", group="Connectivity",
        defaults={**_PASS, "service_time_ms": _ln(1.0, 0.3), "workers_per_replica": 5000, "replicas": 1})
variant(S, "dedicated_interconnect", "Dedicated Interconnect", "Private link to a cloud region "
        "(Direct Connect, ExpressRoute).", category="network", icon="cable", group="Connectivity",
        defaults={**_PASS, "service_time_ms": _c(2), "replicas": 1})
variant(NET_GEAR, "nvlink_switch", "NVLink Switch", "NVLink/NVSwitch fabric joining GPUs into one domain.",
        icon="cable", group="GPU fabric",
        defaults={"bandwidth_gbps": 14_400, "ports": 72, "power_w": 3000, "price": 250_000})
variant(NET_GEAR, "roce_fabric", "RoCE Ethernet Fabric", "Spine-leaf RDMA-over-Ethernet fabric for GPU clusters.",
        icon="network", group="GPU fabric",
        defaults={"bandwidth_gbps": 800, "ports": 64, "power_w": 2000, "price": 60_000})

# -- Data centre -----------------------------------------------------------------
variant(infra.CoolingModel, "liquid_cooling", "Direct Liquid Cooling", "Cold-plate liquid cooling with a CDU; "
        "required for dense GPU racks.", icon="droplet", group="Cooling",
        defaults={"cooling_type": "direct_liquid", "cop": 15.0, "price": 900_000})
variant(infra.CoolingModel, "immersion_cooling", "Immersion Cooling", "Servers immersed in dielectric fluid.",
        icon="droplet", group="Cooling", defaults={"cooling_type": "immersion", "cop": 25.0, "price": 1_200_000})
variant(infra.CoolingModel, "chiller_plant", "Chiller Plant", "Chilled-water plant with cooling towers.",
        group="Cooling", defaults={"cooling_type": "air", "cop": 5.0, "price": 1_500_000})
for _t in ("transformer", "generator", "battery_storage", "pdu", "ups"):
    get(_t).group = "Power"
get("renewable_supply").group = "Energy sourcing"
get("cooling_system").group = "Cooling"


# ---------------------------------------------------------------------------
# Palette groups for the core plugins (variants set their own above)
# ---------------------------------------------------------------------------
_GROUPS = {
    "Clients & edge": ["client", "dns", "cdn"],
    "Edge & API": ["api_gateway", "load_balancer", "reverse_proxy", "rate_limiter"],
    "Services": ["app_server", "microservice"],
    "Databases": ["postgres", "sql_database", "nosql_database", "search_engine"],
    "Caching": ["redis"],
    "Storage": ["object_storage", "distributed_file_system"],
    "Messaging": ["kafka", "rabbitmq"],
    "Third-party services": ["external_api"],
    "LLM serving": ["llm", "gpu_server", "inference_server", "inference_gateway", "model_router", "semantic_cache"],
    "Multimodal & ML models": ["multimodal_llm", "media_model"],
    "Retrieval & data": ["embedding_model", "vector_db", "reranker", "rag_pipeline"],
    "Agents & tools": ["ai_agent", "agent_orchestrator", "human_review"],
    "Safety & evaluation": ["guardrail_service", "evaluation_service"],
    "Training & batch": ["training_workload", "model_registry"],
    "Servers & VMs": ["cpu_instance", "memory_instance", "virtual_machine", "gpu_instance"],
    "Containers & serverless": ["container", "serverless_function"],
    "Clusters": ["kubernetes_cluster", "distributed_workers"],
    "Batch & scheduling": ["scheduled_job"],
    "Routing & security": ["network_switch", "router", "firewall", "load_balancing_network"],
    "Connectivity": ["private_network", "inter_region_link", "network_interface"],
    "GPU fabric": ["infiniband"],
    "Sites": ["datacenter_region", "availability_zone"],
    "Racks": ["server_rack", "gpu_rack", "storage_rack", "network_rack"],
}
for _g, _types in _GROUPS.items():
    for _t in _types:
        get(_t).group = _g
