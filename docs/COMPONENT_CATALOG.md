# Component catalogue

ArchSim AI ships **136 component types** in 5 categories. Every type is a plugin with a typed, versioned configuration schema (rendered as a form in the Studio), allowed connection types, a simulation behaviour, failure characteristics and economics. Variants reuse a core behaviour model with defaults tuned to the product; the *Behaves as* column names that model.

> Defaults are planning reference points, not vendor benchmarks. Tune them, or replace them with measurements from the real-execution adapters.

_Generated from the plugin registry by `scripts/generate_catalog_doc.py`; do not edit by hand._

| Category | Types |
|---|---|
| [Traditional infrastructure](#traditional-infrastructure) | 51 |
| [AI infrastructure](#ai-infrastructure) | 36 |
| [Compute](#compute) | 19 |
| [Network](#network) | 14 |
| [Data centre](#data-centre) | 16 |

## Traditional infrastructure

### Clients & edge

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **CDN** | `cdn` | CDN (edge hits) | http | Edge cache. Hits are served at the edge, misses go to the origin. |
| **Client** | `client` | — | entry point | Users or client applications generating traffic. Entry point for workloads. |
| **DNS** | `dns` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Name resolution (cached); adds a small lookup latency. |

### Services

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **Application Server** | `app_server` | worker pool + queue | data_transfer, http, message_consume, rpc, storage_access, tool_call | Stateless application tier. Worker pool with queueing; calls cache, database and other dependencies. |
| **Microservice** | `microservice` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Independently deployed service with its own worker pool. |

### Edge & API

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **API Gateway** | `api_gateway` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Authentication, rate limiting and routing to backend services. |
| **Global Load Balancer** | `global_load_balancer` | `load_balancer` | http, rpc | Anycast / GSLB routing users to the nearest healthy region. |
| **GraphQL / BFF Gateway** | `graphql_gateway` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Backend-for-frontend that fans out to several services in parallel and merges the results. |
| **Identity Provider** | `identity_provider` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | OAuth2 / OIDC token issuing and validation (Auth0, Keycloak, Cognito). |
| **Load Balancer** | `load_balancer` | load balancing | http, rpc | Distributes requests across backends with health checking. |
| **Rate Limiter** | `rate_limiter` | — | http, inference, rpc, tool_call | Token-bucket admission control. Requests above the configured rate and burst are rejected with rate_limited (retryable by callers), protecting the dependencies behind it. |
| **Realtime / WebSocket Gateway** | `websocket_gateway` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Long-lived connections for push updates, chat and collaboration. |
| **Reverse Proxy** | `reverse_proxy` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | TLS termination and proxying (nginx/envoy). |
| **Web Application Firewall** | `waf` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | L7 request inspection (OWASP rules, bot filtering). |

### Databases

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **Cassandra / ScyllaDB** | `cassandra` | `postgres` | database_query, storage_access, tool_call | Wide-column store optimised for high write throughput. |
| **Connection Pooler** | `connection_pooler` | `app_server` | database_query | PgBouncer / RDS Proxy: caps database connections; excess queries queue at the pooler instead of overloading the database. |
| **Distributed SQL** | `distributed_sql` | `postgres` | database_query, storage_access, tool_call | Spanner / CockroachDB / YugabyteDB: consensus-replicated SQL. |
| **DynamoDB / Managed KV** | `dynamodb` | `postgres` | database_query, storage_access, tool_call | Serverless key-value database with single-digit ms latency. |
| **Graph Database** | `graph_database` | `postgres` | database_query, storage_access, tool_call | Neo4j / Neptune: relationship traversals. |
| **MongoDB** | `mongodb` | `postgres` | database_query, storage_access, tool_call | Document database with flexible schemas. |
| **NoSQL Database** | `nosql_database` | `postgres` | database_query, storage_access, tool_call | Key-value / document store with high connection limits. |
| **PostgreSQL** | `postgres` | database (connections, replicas, contention) | database_query, storage_access, tool_call | Relational database with connection-limited query processing and optional read replicas. |
| **SQL Database** | `sql_database` | `postgres` | database_query, storage_access, tool_call | Generic relational database (MySQL, SQL Server...). |
| **Search Engine** | `search_engine` | `app_server` | database_query, http, rpc, tool_call | Full-text search cluster (Elasticsearch/OpenSearch). |
| **Time-series Database** | `time_series_db` | `postgres` | database_query, storage_access, tool_call | InfluxDB / TimescaleDB / Prometheus TSDB. |

### Caching

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **Memcached** | `memcached` | `redis` | cache_access | Multi-threaded in-memory key-value cache. |
| **Redis** | `redis` | cache (hit ratio) | cache_access | In-memory cache. Reads hit with the configured ratio; misses fall through to the database. |

### Messaging

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **Apache Pulsar** | `pulsar` | `kafka` | message_publish | Multi-tenant pub/sub with tiered storage. |
| **Event Bus** | `event_bus` | `kafka` | message_publish | Rule-based event routing (EventBridge, Eventarc). |
| **Event Stream (Kinesis)** | `kinesis` | `kafka` | message_publish | Managed sharded event stream. |
| **Kafka** | `kafka` | log / queue (partitions, consumer lag) | message_publish | Durable log. Producers publish asynchronously; consumer groups process at their own rate (lag). |
| **Managed Queue (SQS)** | `sqs` | `kafka` | message_publish | Fully managed message queue; higher publish latency, no brokers to run. |
| **NATS JetStream** | `nats` | `kafka` | message_publish | Lightweight, low-latency messaging. |
| **Pub/Sub Topic (SNS)** | `pubsub` | `kafka` | message_publish | Fan-out topic: every subscriber receives every message. |
| **RabbitMQ** | `rabbitmq` | broker queue | message_publish | Message broker with competing consumers. |

### Storage

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **Block Storage** | `block_storage` | `app_server` | data_transfer, storage_access | Network block volume (EBS, Persistent Disk) with IOPS limits. |
| **Distributed File System** | `distributed_file_system` | `app_server` | data_transfer, http, storage_access | HDFS/Ceph-style file storage. |
| **Object Storage** | `object_storage` | object storage | data_transfer, http, storage_access, tool_call | S3-compatible storage: first-byte latency plus size-dependent transfer time. |

### Third-party services

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **Email Service** | `email_service` | `external_api` | http, inference, message_consume, rpc, tool_call | Transactional email (SES, SendGrid). |
| **External API** | `external_api` | third-party (rate limits, per-call price) | http, inference, message_consume, rpc, tool_call | Third-party SaaS dependency outside your control: provider latency, concurrency and rate limits (429), intrinsic error rate and per-call pricing. |
| **Payment Gateway** | `payment_gateway` | `external_api` | http, inference, message_consume, rpc, tool_call | Card payments provider (Stripe, Adyen). |
| **SMS / Push Gateway** | `sms_gateway` | `external_api` | http, inference, message_consume, rpc, tool_call | SMS and push notifications (Twilio, FCM, APNs). |

### Analytics

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **Data Lake** | `data_lake` | `object_storage` | data_transfer, http, storage_access, tool_call | Object storage with an open table format (Iceberg / Delta / Hudi) for analytics and ML. |
| **Data Warehouse** | `data_warehouse` | `postgres` | database_query, storage_access, tool_call | Columnar analytics (Snowflake, BigQuery, ClickHouse, Redshift). |

### Processing

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **Batch Processor (Spark)** | `batch_processor` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Distributed batch compute for large data jobs. |
| **ETL Pipeline** | `etl_pipeline` | `scheduled_job` | traffic source | Scheduled extract-transform-load into a warehouse or lake. |
| **Stream Processor** | `stream_processor` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Flink / Kafka Streams / Spark Streaming: stateful event processing consuming from a log. |
| **Workflow Engine** | `workflow_engine` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Durable workflows (Temporal, Step Functions, Airflow). |

### Platform services

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **Feature Flags / Config** | `feature_flags` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Runtime configuration and feature flag evaluation. |
| **Observability Pipeline** | `observability_pipeline` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Log, metric and trace ingestion (OpenTelemetry Collector, Vector, Fluent Bit). |
| **Secrets Manager** | `secrets_manager` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Secret storage and retrieval (Vault, Secrets Manager). |


## AI infrastructure

### LLM serving

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **GPU Inference Server** | `gpu_server` | continuous-batching GPU serving | http, inference, rpc | GPU node serving a self-hosted LLM with continuous batching, prefill/decode, KV-cache allocation and tensor parallelism (analytical model). |
| **Inference Gateway** | `inference_gateway` | — | http, inference, rpc | Front door for inference: auth, routing and load balancing across model servers. |
| **Inference Server (vLLM)** | `inference_server` | `gpu_server` | http, inference, rpc | Model server process (e.g. vLLM) on GPUs; same model as GPU server. |
| **LLM** | `llm` | LLM (hosted or self-hosted) | http, inference, rpc, tool_call | Large language model endpoint. Uses hosted latency/price profiles, or delegates to connected GPU inference servers when self-hosted. |
| **Model Router** | `model_router` | — | http, inference, rpc | Routes each inference request to one model by weight or edge condition (e.g. input_tokens>2000). |
| **Semantic Cache** | `semantic_cache` | — | http, inference, rpc, tool_call | Caches LLM responses keyed on prompt-embedding similarity. Hits return without calling the model, saving tokens and GPU time; misses forward to the model behind it. |

### Multimodal & ML models

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **Image Generation** | `image_generation` | `media_model` | http, inference, message_consume, rpc, tool_call | Diffusion model (SDXL / Flux-class); one image per request. |
| **ML Model Server** | `ml_model_server` | `media_model` | http, inference, message_consume, rpc, tool_call | Classical ML inference (XGBoost, scikit-learn, ONNX) on CPU. |
| **Media Model** | `media_model` | payload-scaled inference | http, inference, message_consume, rpc, tool_call | Inference whose cost scales with payload units (audio seconds, images, video frames, rows). |
| **Multimodal LLM** | `multimodal_llm` | — | http, inference, rpc, tool_call | LLM accepting images/audio; payloads add input tokens. |
| **Speech-to-Text** | `speech_to_text` | `media_model` | http, inference, message_consume, rpc, tool_call | ASR (Whisper-class); cost scales with audio duration. |
| **Text-to-Speech** | `text_to_speech` | `media_model` | http, inference, message_consume, rpc, tool_call | Neural TTS; cost scales with generated audio length. |
| **Vision / OCR Model** | `vision_model` | `media_model` | http, inference, message_consume, rpc, tool_call | Document understanding, OCR and detection; scales with pages. |

### Retrieval & data

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **Embedding Model** | `embedding_model` | — | http, inference, rpc, tool_call | Converts text to vectors; throughput-limited per replica. |
| **Knowledge Graph** | `knowledge_graph` | `postgres` | database_query, storage_access, tool_call | Entity-relationship store for GraphRAG and agent reasoning. |
| **Online Feature Store** | `feature_store` | `redis` | cache_access | Low-latency feature serving for ML models (Feast, Tecton). |
| **RAG Ingestion Pipeline** | `document_ingestion` | `scheduled_job` | traffic source | Scheduled chunk → embed → upsert pipeline that keeps a vector index fresh (stages are the outgoing edges, in order). |
| **RAG Pipeline** | `rag_pipeline` | — | http, inference, rpc, tool_call | Calls dependencies in edge order (embed -> retrieve -> rerank -> generate); adds retrieved context. |
| **Reranker** | `reranker` | `app_server` | http, inference, rpc, tool_call | Cross-encoder reranking of retrieved candidates. |
| **Vector Database** | `vector_db` | vector search | database_query, http, rpc, storage_access, tool_call | ANN search. Latency grows with index size (log for HNSW/IVF, linear for flat) and top_k. |

### Agents & tools

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **AI Agent** | `ai_agent` | — | agent_handoff, http, message_consume, rpc, tool_call | LLM-driven agent: model calls interleaved with tool calls; context grows each step. |
| **Agent Memory Store** | `agent_memory` | `vector_db` | database_query, http, rpc, storage_access, tool_call | Long-term agent memory: episodic and semantic recall over past interactions. |
| **Agent Orchestrator** | `agent_orchestrator` | — | agent_handoff, http, message_consume, rpc, tool_call | Runs a multi-agent workflow: sequential, parallel (critical path), supervisor-worker, hierarchical or conditional routing. |
| **Browser Automation Tool** | `browser_tool` | `app_server` | http, rpc, tool_call | Headless browser sessions for agents (page loads, clicks). |
| **Code Execution Sandbox** | `code_sandbox` | `serverless_function` | http, rpc, tool_call | Isolated sandbox (Firecracker / gVisor) where agents run generated code; cold starts dominate short executions. |
| **Human Review** | `human_review` | — | agent_handoff, http, message_consume, rpc, tool_call | Human-in-the-loop approval: a sampled share of requests waits for one of N reviewers (minutes, not milliseconds); rejected items fail. Others pass straight through. |
| **MCP Tool Server** | `mcp_server` | `app_server` | http, rpc, tool_call | Model Context Protocol server exposing tools and data to agents. |
| **Web Search API** | `web_search_api` | `external_api` | http, rpc, tool_call | Search provider used as an agent tool. |

### Training & batch

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **Batch Inference Job** | `batch_inference_job` | `scheduled_job` | traffic source | Offline LLM processing of a backlog (classification, summarisation, evals) on a schedule; competes with online traffic for the same model. |
| **Fine-tuning Job** | `fine_tuning_job` | `training_workload` | structural (group / economics) | Supervised / LoRA fine-tuning: periodic GPU-hours on a smaller cluster. |
| **Model Registry** | `model_registry` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Model artefact metadata and download service. |
| **Training Workload** | `training_workload` | GPU-hours (economics) | structural (group / economics) | Background GPU training job: consumes GPU-hours, power and budget (not request-driven). |

### Safety & evaluation

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **Evaluation Service** | `evaluation_service` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Online evaluation / LLM-as-judge scoring. |
| **Guardrail Service** | `guardrail_service` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Safety / policy classification of inputs and outputs. |
| **Model Monitoring** | `model_monitoring` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Drift, quality and cost monitoring of model traffic (consumes asynchronously). |
| **PII Redaction** | `pii_redaction` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Detects and masks personal data before prompts leave your boundary. |


## Compute

### Containers & serverless

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **Container** | `container` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Containerised service instance. |
| **Serverless Function** | `serverless_function` | serverless (cold starts) | http, message_consume, rpc, tool_call | Function-as-a-service with a concurrency limit and cold starts beyond the warm pool. |

### Clusters

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **Distributed Workers** | `distributed_workers` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Background worker pool (queue consumers, batch jobs). |
| **HPC / Slurm Cluster** | `hpc_cluster` | `training_workload` | structural (group / economics) | Batch-scheduled GPU cluster for training and research jobs. |
| **Kubernetes Cluster** | `kubernetes_cluster` | — | structural (group / economics) | Container orchestration boundary; group services inside it. |
| **Ray Cluster** | `ray_cluster` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Distributed Python compute (Ray tasks / actors / Serve). |

### Batch & scheduling

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **Scheduled Job** | `scheduled_job` | self-triggering batch | traffic source | Self-triggering batch work (cron). Every interval it processes a batch of items against its dependencies with bounded parallelism; reports run duration and overruns. |

### Servers & VMs

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **Bare-metal Server** | `bare_metal_server` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Dedicated physical server (no hypervisor). |
| **CPU Instance** | `cpu_instance` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | General-purpose VM running a workload. |
| **Edge Compute Node** | `edge_node` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Compute at the network edge, close to users or devices. |
| **GPU Instance** | `gpu_instance` | `gpu_server` | http, inference, rpc | Cloud GPU VM serving a model. |
| **Memory Instance** | `memory_instance` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Memory-optimised VM. |
| **Spot / Preemptible Pool** | `spot_instance_pool` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Discounted capacity that the provider can reclaim; defaults to a preemption rate (Failure tab) with replacement delay. |
| **Virtual Machine** | `virtual_machine` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Virtual machine running a service. |

### Accelerators

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **AWS Inferentia Instance** | `inferentia_instance` | `gpu_server` | http, inference, rpc | Inferentia2 instance for cost-efficient inference. |
| **AWS Trainium Instance** | `trainium_instance` | `gpu_server` | http, inference, rpc | Trainium2 instance serving a model (Neuron SDK). |
| **Intel Gaudi Server** | `gaudi_server` | `gpu_server` | http, inference, rpc | 8× Gaudi 3 accelerator server. |
| **NVIDIA GB200 NVL72** | `gb200_nvl72` | `gpu_server` | http, inference, rpc | Rack-scale system: 72 Blackwell GPUs in one NVLink domain. |
| **TPU Slice** | `tpu_pod` | `gpu_server` | http, inference, rpc | Google Cloud TPU slice serving a model (XLA). |


## Network

### Connectivity

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **Dedicated Interconnect** | `dedicated_interconnect` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Private link to a cloud region (Direct Connect, ExpressRoute). |
| **Inter-region Link** | `inter_region_link` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | WAN link between regions (propagation latency). |
| **NAT Gateway** | `nat_gateway` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Outbound internet access for private subnets. |
| **Network Interface** | `network_interface` | — | structural (group / economics) | Server NIC (bandwidth and power accounting). |
| **Private Network** | `private_network` | — | structural (group / economics) | VPC / private network boundary. |
| **VPN Gateway** | `vpn_gateway` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Encrypted site-to-site or client VPN tunnel. |

### GPU fabric

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **InfiniBand / GPU Interconnect** | `infiniband` | fabric (capex, power) | structural (group / economics) | High-speed GPU fabric (multi-node tensor/pipeline parallelism, training). |
| **NVLink Switch** | `nvlink_switch` | `infiniband` | structural (group / economics) | NVLink/NVSwitch fabric joining GPUs into one domain. |
| **RoCE Ethernet Fabric** | `roce_fabric` | `infiniband` | structural (group / economics) | Spine-leaf RDMA-over-Ethernet fabric for GPU clusters. |

### Routing & security

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **Firewall** | `firewall` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Stateful inspection; adds per-request inspection latency. |
| **Network Load Balancer** | `load_balancing_network` | `load_balancer` | http, rpc | L4 load balancing fabric. |
| **Network Switch** | `network_switch` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | L2/L3 switching hop. |
| **Router** | `router` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Routing hop between networks. |
| **Service Mesh Sidecar** | `service_mesh` | `app_server` | data_transfer, http, message_consume, rpc, storage_access, tool_call | Envoy / Istio / Linkerd proxy: mTLS, retries, telemetry. |


## Data centre

### Sites

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **Availability Zone** | `availability_zone` | — | structural (group / economics) | Failure domain inside a region. |
| **Data-centre Region** | `datacenter_region` | — | structural (group / economics) | Region / data-centre boundary. Children inherit its region for pricing, energy and failures. |

### Racks

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **GPU Rack** | `gpu_rack` | — | structural (group / economics) | High-density GPU rack (liquid or rear-door cooling typical above ~30 kW). |
| **Network Rack** | `network_rack` | — | structural (group / economics) | Switching and routing equipment. |
| **Server Rack** | `server_rack` | — | structural (group / economics) | Rack with power budget; contained servers count toward its kW load. |
| **Storage Rack** | `storage_rack` | — | structural (group / economics) | Storage servers; capacity and power. |

### Power

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **Backup Generator** | `generator` | — | structural (group / economics) | Standby power for utility outages; capital and standby cost (not in the normal power path). |
| **Battery Energy Storage** | `battery_storage` | — | structural (group / economics) | Battery energy storage (BESS) for ride-through and peak shaving; capital cost. |
| **Power Distribution Unit** | `pdu` | — | structural (group / economics) | Distributes power to racks; conversion losses count toward facility energy. |
| **Transformer / Substation** | `transformer` | — | structural (group / economics) | Medium-to-low voltage conversion; its losses sit in series with UPS and PDU losses. |
| **UPS** | `ups` | — | structural (group / economics) | Uninterruptible power supply; efficiency losses and ride-through capacity. |

### Cooling

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **Chiller Plant** | `chiller_plant` | `cooling_system` | structural (group / economics) | Chilled-water plant with cooling towers. |
| **Cooling System** | `cooling_system` | cooling (COP → PUE) | structural (group / economics) | Removes IT heat; consumes IT_kW / COP of electrical power. |
| **Direct Liquid Cooling** | `liquid_cooling` | `cooling_system` | structural (group / economics) | Cold-plate liquid cooling with a CDU; required for dense GPU racks. |
| **Immersion Cooling** | `immersion_cooling` | `cooling_system` | structural (group / economics) | Servers immersed in dielectric fluid. |

### Energy sourcing

| Component | Type | Behaves as | Accepts | Description |
|---|---|---|---|---|
| **Renewable Energy Supply** | `renewable_supply` | — | structural (group / economics) | On-site solar/wind or a power purchase agreement covering a share of facility energy; blends the electricity price and carbon intensity of its region. |

## Accelerator catalogue

Version `2026.2`. Dense peak figures from vendor datasheets; prices are illustrative and overridable per project.

| Accelerator | Vendor | Memory (GB) | Bandwidth (GB/s) | BF16 TFLOPS | FP8 TFLOPS | TDP (W) | $/GPU-h |
|---|---|---|---|---|---|---|---|
| H100-SXM | NVIDIA | 80 | 3,350 | 989 | 1,979 | 700 | 2.8 |
| H200-SXM | NVIDIA | 141 | 4,800 | 989 | 1,979 | 700 | 3.6 |
| B200 | NVIDIA | 192 | 8,000 | 2,250 | 4,500 | 1000 | 5.5 |
| A100-80GB | NVIDIA | 80 | 2,039 | 312 | 312 | 400 | 1.6 |
| L40S | NVIDIA | 48 | 864 | 362 | 733 | 350 | 1.0 |
| L4 | NVIDIA | 24 | 300 | 121 | 242 | 72 | 0.7 |
| A10G | NVIDIA | 24 | 600 | 125 | 125 | 300 | 1.0 |
| MI300X | AMD | 192 | 5,300 | 1,307 | 2,615 | 750 | 2.6 |
| GB200 | NVIDIA | 186 | 8,000 | 2,500 | 5,000 | 1200 | 6.5 |
| B300 | NVIDIA | 288 | 8,000 | 2,500 | 5,000 | 1400 | 7.0 |
| H20 | NVIDIA | 96 | 4,000 | 148 | 296 | 400 | 1.4 |
| RTX-PRO-6000 | NVIDIA | 96 | 1,792 | 500 | 1,000 | 600 | 1.6 |
| MI325X | AMD | 256 | 6,000 | 1,307 | 2,615 | 1000 | 3.0 |
| MI355X | AMD | 288 | 8,000 | 2,500 | 5,000 | 1400 | 4.5 |
| Gaudi3 | Intel | 128 | 3,700 | 1,835 | 1,835 | 900 | 2.0 |
| TPU-v5e | Google | 16 | 819 | 197 | 394 | 250 | 1.2 |
| TPU-v5p | Google | 95 | 2,765 | 459 | 918 | 450 | 4.2 |
| TPU-v6e | Google | 32 | 1,640 | 918 | 1,836 | 350 | 2.7 |
| Trainium2 | AWS | 96 | 2,900 | 667 | 1,299 | 500 | 2.2 |
| Inferentia2 | AWS | 32 | 820 | 190 | 190 | 175 | 0.55 |

## Model catalogue

| Model | Params (B) | Active (B) | Layers | Context | Notes |
|---|---|---|---|---|---|
| `llama-3.1-8b` | 8.03 | 8.03 | 32 | 131,072 | dense; Meta Llama 3.1 model card |
| `llama-3.1-70b` | 70.6 | 70.6 | 80 | 131,072 | dense; Meta Llama 3.1 model card |
| `llama-3.1-405b` | 405.9 | 405.9 | 126 | 131,072 | dense; Meta Llama 3.1 model card |
| `mistral-7b` | 7.24 | 7.24 | 32 | 32,768 | dense; Mistral 7B model card |
| `mixtral-8x7b` | 46.7 | 12.9 | 32 | 32,768 | MoE; Mixtral 8x7B model card |
| `qwen2.5-32b` | 32.8 | 32.8 | 64 | 131,072 | dense; Qwen2.5 model card |
| `bge-large-embed` | 0.335 | 0.335 | 24 | 512 | dense; BGE model card |
| `llama-3.3-70b` | 70.6 | 70.6 | 80 | 131,072 | dense; Meta Llama 3.3 model card |
| `llama-4-scout` | 109 | 17 | 48 | 262,144 | MoE; Meta Llama 4 Scout model card (MoE, 16 experts); serving context capped |
| `llama-4-maverick` | 400 | 17 | 48 | 262,144 | MoE; Meta Llama 4 Maverick model card (MoE, 128 experts); serving context capped |
| `deepseek-v3` | 671 | 37 | 61 | 131,072 | MoE; DeepSeek-V3 technical report (MoE; MLA latent KV of 576 values/token/layer approximated as kv_heads=1, head_dim=288) |
| `deepseek-r1` | 671 | 37 | 61 | 131,072 | MoE; DeepSeek-R1 model card (same architecture as V3; reasoning model with long outputs) |
| `qwen3-235b-a22b` | 235 | 22 | 94 | 131,072 | MoE; Qwen3 technical report (MoE) |
| `qwen3-32b` | 32.8 | 32.8 | 64 | 131,072 | dense; Qwen3 technical report |
| `qwen2.5-72b` | 72.7 | 72.7 | 80 | 131,072 | dense; Qwen2.5 model card |
| `gemma-3-27b` | 27.4 | 27.4 | 62 | 131,072 | dense; Gemma 3 technical report (global-attention KV assumed for all layers: conservative) |
| `phi-4` | 14.7 | 14.7 | 40 | 16,384 | dense; Microsoft Phi-4 model card |
| `mistral-large-2` | 123 | 123 | 88 | 131,072 | dense; Mistral Large 2 model card |
| `gpt-oss-120b` | 117 | 5.1 | 36 | 131,072 | MoE; OpenAI gpt-oss model card (MoE) |
| `gpt-oss-20b` | 21 | 3.6 | 24 | 131,072 | MoE; OpenAI gpt-oss model card (MoE) |
| `hosted-frontier` (hosted API) | — | — | — | 200,000 | $3.0/M in, $15.0/M out |
| `hosted-balanced` (hosted API) | — | — | — | 200,000 | $1.0/M in, $5.0/M out |
| `hosted-small` (hosted API) | — | — | — | 128,000 | $0.25/M in, $1.25/M out |
| `hosted-embedding` (hosted API) | — | — | — | 8,192 | $0.02/M in, $0.0/M out |
| `hosted-reasoning` (hosted API) | — | — | — | 200,000 | $5.0/M in, $25.0/M out |
