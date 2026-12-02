<div align="center">

# ArchSim AI

**A system design and infrastructure simulator for the AI era.**

Design an architecture visually, from user traffic and load balancers to multi-agent workflows, GPU
inference clusters and data-centre power. Then run it under load, break it on purpose, price it, and
ask an AI engineer why it behaved the way it did.

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![SimPy](https://img.shields.io/badge/SimPy-discrete--event-5A4FCF)
![React](https://img.shields.io/badge/React_18-20232A?logo=react&logoColor=61DAFB)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?logo=typescript&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?logo=postgresql&logoColor=white)
![Claude](https://img.shields.io/badge/Claude-tool--calling-D97757)
![Tests](https://img.shields.io/badge/tests-52_passing-2EA44F)

[Overview](#overview) · [Features](#features) · [Architecture](#architecture) · [Getting started](#getting-started) · [Validation](#validation) · [Documentation](#documentation)

</div>

![Architecture Studio during a live simulation: three application servers saturate while queues build](docs/images/studio-live.png)
<p align="center"><sub>A live run in the Architecture Studio. Load ramps to 1,600 req/s; the three application servers saturate (red outline) and their queues pass 3,000 requests, while PostgreSQL stays at 19% utilisation.</sub></p>

---

## Overview

System design is usually learned from diagrams that never run. ArchSim AI makes them run. Every
design choice (a cache, a replica count, a retry policy, a GPU type, a tensor-parallel degree, a
cooling system) has consequences you can **observe**, **measure** and **explain**:

- **Observe:** watch traffic flow through the canvas, see where queues build, and see failures spread.
- **Measure:** read latency percentiles, throughput, saturation, cost per request or token, energy and
  carbon from a seeded, reproducible discrete-event simulation.
- **Explain:** get the root cause rather than the symptom, plus reviewable changes that are applied as
  new versions and verified by re-running the simulation.

It is built for engineers preparing architecture decisions, platform teams sizing LLM serving, and
learners who want intuition for distributed systems that a whiteboard cannot give.

## Features

### Architecture Studio
A React Flow canvas with **136 component types** in five categories, organised into palette groups
and searchable. The [full catalogue](docs/COMPONENT_CATALOG.md) is generated from the code.

| Category | Highlights |
|---|---|
| **Traditional (51)** | Load balancers, WAF, API and GraphQL gateways, rate limiters, service tiers, PostgreSQL, MongoDB, Cassandra, DynamoDB, distributed SQL, warehouses, time-series and graph databases, connection poolers, Redis and Memcached, Kafka, Pulsar, NATS, SQS, pub/sub, stream and batch processors, workflow engines, ETL, payments, email, SMS |
| **AI (36)** | Hosted and self-hosted LLMs, GPU inference servers, inference gateways, model routers, semantic caches, embeddings, rerankers, vector stores, RAG pipelines, RAG ingestion, agents, orchestrators, MCP tool servers, code sandboxes, browser tools, agent memory, knowledge graphs, guardrails, PII redaction, evaluation, model monitoring, human review, speech-to-text, text-to-speech, image generation, vision/OCR, classical ML, batch inference, fine-tuning |
| **Compute (19)** | VMs, bare metal, spot pools with preemption, containers, serverless, Kubernetes, Ray, HPC/Slurm, edge nodes, scheduled jobs, and accelerators: NVIDIA (H100 to GB200 NVL72), AMD MI300X–MI355X, Intel Gaudi 3, Google TPU v5e/v5p/v6e, AWS Trainium2 and Inferentia2 |
| **Network (14)** | Switches, routers, firewalls, service mesh, NAT and VPN gateways, dedicated interconnects, inter-region links, InfiniBand, NVLink and RoCE fabrics |
| **Data centre (16)** | Regions and zones, server, GPU, storage and network racks, PDUs, UPS, transformers, generators, battery storage, air, liquid and immersion cooling, chiller plants, renewable supply / PPAs |

Every component's configuration form is generated from its typed schema. Connections are typed
(HTTP, RPC, database query, inference, agent handoff, tool call, …) and validated as you draw them.
Saved versions are immutable and can be duplicated, exported and imported. Ten starter templates
range from the classic load-balancer experiment to an enterprise LLM platform, event-driven commerce,
a voice AI agent and a Blackwell AI factory.

### Discrete-event simulation engine
Written in Python on SimPy and independent of the web stack. It models:
- finite worker pools and bounded queues;
- network latency, jitter and bandwidth;
- timeouts that keep consuming callee resources, retries with back-off, and circuit breakers;
- parallel fan-out along the critical path;
- autoscaling with provisioning delay;
- crash, degradation, capacity-loss, partition and whole-region failures.

Workloads include ramps, spikes, flash crowds, periodic traffic, closed-loop users and trace replay.
Runs are seeded and reproducible, and replications report 95% confidence intervals.

### AI and GPU infrastructure
- **Agent workflows:** sequential, parallel, supervisor, hierarchical and conditional patterns, with
  tool calls, MCP servers, sandboxes, growing context windows and human-in-the-loop review.
- **LLM serving:** a continuous-batching scheduler with KV-cache admission, a prefill/decode roofline,
  tensor/pipeline parallelism, **prefix caching** and **speculative decoding**. Reports TTFT, TPOT and
  tokens per second, for dense and mixture-of-experts models (Llama 3/4, DeepSeek-V3/R1, Qwen3, gpt-oss, …)
  on 20 accelerators.
- **LLM platform patterns:** semantic caching, model routing, rate limiting, and batch inference jobs
  that compete with online traffic for the same GPUs.
- **Capacity planner:** the cheapest GPU configuration that meets a target load.

### Economics, energy and carbon
- Cloud rental vs self-hosted capex, third-party API usage and human-review cost.
- PUE derived from the cooling, UPS, PDU and transformer you model; electricity tariffs, idle vs loaded
  power, and carbon intensity blended with renewable supply.
- Unit economics: cost per request, per million tokens and per completed agent workflow.

### Observability
Windowed time series for every component, latency attribution (queueing vs service time), sampled
request traces, and a metric explorer linked to a heat-mapped view of the architecture.
- **OpenTelemetry:** sampled traces export as OTLP to Jaeger, Tempo or any collector, with each
  component as its own service. The HTTP adapter propagates W3C `traceparent`, so real services' traces
  join the same trace ids.
- **Prometheus and Grafana:** the platform exposes `/metrics`; an optional Compose profile starts
  Prometheus, Grafana (with a provisioned dashboard) and Jaeger.

### AI Engineering Assistant
Uses Claude with tool calling over the platform's own analysis APIs. Answers are labelled
**Observed**, **Estimate**, **Hypothesis** or **Suggested change**, so measurement is never mixed with
speculation. The assistant cannot edit your design: it proposes changes, and you apply them as a new
version. Without an API key, a deterministic analyst uses the same tools.

### Hybrid execution
Optional adapters measure real components: HTTP, Redis, PostgreSQL, Kafka, Docker, Kubernetes,
Ray Serve, LangGraph and vLLM. The measured latency distributions then replace modelled ones, and the
simulation extrapolates to the target load. Every result is labelled *simulated*, *measured* or
*measured-derived*. Any workload can be exported as a **k6** script with the same arrival process, so
predictions can be checked against a real load test.

### Challenges
Six graded scenarios: *Scale the web tier*, *Take load off the database*, *Drain the event backlog*,
*Survive a database outage*, *Serve Llama 70B at 25 req/s* and *Affordable multi-agent research*.
Each is scored, with a leaderboard.

<table>
  <tr>
    <td width="50%"><img src="docs/images/results.png" alt="Simulation results with throughput, latency percentiles, bottlenecks and latency attribution"/><br/><sub><b>Results.</b> Throughput levels off at about 1,120 req/s while p99 climbs to 6.3 s. The bottleneck panel shows the evidence for each overloaded component.</sub></td>
    <td width="50%"><img src="docs/images/observability.png" alt="Observability metric explorer with a heat-mapped architecture"/><br/><sub><b>Observability.</b> Per-component utilisation over time, linked to a heat-mapped view of the architecture.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/llm-platform-live.png" alt="Enterprise LLM platform template running live"/><br/><sub><b>Enterprise LLM platform.</b> WAF, rate limiter, PII redaction, semantic cache and a model router in front of self-hosted gpt-oss and a frontier API. The H100 pool saturates while the rate limiter sheds load.</sub></td>
    <td width="50%"><img src="docs/images/commerce.png" alt="Event-driven commerce template"/><br/><sub><b>Event-driven commerce.</b> GraphQL BFF fan-out, PgBouncer in front of Postgres, payments, Kafka feeding a stream processor, emails and a warehouse that a scheduled ETL also loads.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/ai-infra.png" alt="GPU capacity planner for Llama 3.1 70B"/><br/><sub><b>AI Infrastructure.</b> KV-cache capacity, the batch-size vs throughput curve, and the cheapest GPU option for a target load.</sub></td>
    <td width="50%"><img src="docs/images/economics.png" alt="Data-centre economics comparing cloud and self-hosted"/><br/><sub><b>Economics.</b> Cloud vs self-hosted at the same utilisation, with energy, PUE and carbon.</sub></td>
  </tr>
</table>

## Architecture

```mermaid
flowchart LR
    subgraph Client
        SPA["React SPA<br/>React Flow · Zustand · TanStack Query"]
    end
    subgraph Server["FastAPI modular monolith"]
        API["REST /api/v1"]
        WS["WebSocket<br/>live progress"]
        MGR["Simulation manager"]
        AST["AI assistant<br/>tool loop"]
    end
    subgraph Workers["Worker processes"]
        ENG["Simulation engine<br/>SimPy · pure Python"]
        ADP["Real-execution adapters<br/>(opt-in, approved per run)"]
    end
    DB[("PostgreSQL")]
    LLM[("Claude API<br/>(optional)")]

    SPA --> API
    WS --> SPA
    API --> MGR --> ENG
    ENG -. progress .-> WS
    ENG -.-> ADP
    API <--> DB
    AST --> API
    AST -.-> LLM
```

The design follows a few principles:

- **The engine is a library, not a service.** `engine/` imports nothing from the API, UI or assistant.
  The same input gives the same result from the CLI, a test, a notebook or the API.
- **Component types are plugins.** The simulator core never checks which type a component is. Adding a
  component is one Python class, and the API, validator and UI forms pick it up automatically.
- **Nothing changes silently.** Versions are immutable, recommendations are JSON patches you apply
  explicitly, and calls to real systems need approval for each run.
- **Every number says where it came from.** Results are labelled simulated, measured or
  measured-derived, and estimates are labelled as estimates.

See **[ARCHITECTURE.md](docs/ARCHITECTURE.md)** for the full system design and
**[DESIGN_DECISIONS.md](docs/DESIGN_DECISIONS.md)** for the 24 architecture decision records behind it.

### Tech stack

| Layer | Technologies |
|---|---|
| Simulation | Python 3.11+, SimPy, Pydantic v2, NetworkX |
| Backend | FastAPI, SQLAlchemy 2, PostgreSQL 17 (SQLite in development), WebSockets, multiprocessing workers |
| Frontend | React 18, TypeScript, Vite, @xyflow/react (React Flow), Zustand, TanStack Query, Recharts |
| AI | Anthropic Claude (tool calling, adaptive thinking), deterministic offline fallback |
| Real execution | httpx, redis-py, psycopg, aiokafka, Docker, kubectl, k6 export |
| Observability | OpenTelemetry (OTLP), Prometheus, Grafana, Jaeger |
| Delivery | Multi-stage Docker image, Docker Compose, Make, end-to-end smoke test |

## Getting started

### Prerequisites

- Python 3.11 or newer
- Node.js 20 or newer
- *(optional)* Docker, to run the containerised stack
- *(optional)* An Anthropic API key, to enable the Claude-powered assistant

### Run locally

```bash
cd archsim
make setup     # Python virtualenv + web dependencies
```

In two terminals:

```bash
make api       # API on http://127.0.0.1:8000  (OpenAPI docs at /docs)
```

```bash
make web       # UI  on http://localhost:5173
```

Open http://localhost:5173, create an account, and start from a template such as
*First experiment: LB + 3 app servers + DB*.

### Run with Docker Compose

```bash
docker compose up --build -d   # API + built UI on http://localhost:8000, PostgreSQL 17, Redis 7
```

A multi-stage image builds the web app and serves it from the API. The API container reports
its health through `/api/v1/health`. Set `ARCHSIM_SECRET_KEY` so that sign-ins survive container
re-creation, and `ANTHROPIC_API_KEY` to enable the Claude assistant. Real execution is disabled
in this stack unless you enable it deliberately.

Add Prometheus, Grafana (with a provisioned dashboard) and Jaeger:

```bash
docker compose --profile observability up --build -d
```

Grafana runs on http://localhost:3000, Prometheus on :9090 and Jaeger on :16686. Export a run's
traces to Jaeger with `POST /api/v1/simulations/{id}/traces/export`.

To verify any running deployment end to end:

```bash
.venv/bin/python scripts/smoke_test.py http://localhost:8000
```

The smoke test registers a throwaway account, runs a simulation in a worker, follows its WebSocket
stream, and checks results, recommendations, economics, the assistant, challenges and the bundled UI.

### Use the engine on its own

The engine needs no server, database or UI:

```bash
.venv/bin/python -m engine.cli run examples/first_experiment.json --rps 1200 --duration 60
```

```text
requests=61376  throughput=1115.9/s  errors=0.00%
latency ms  p50=2236.3  p95=3602.1  p99=3804.6  max=4014.8
simulated 60.0s in 3.17s wall clock
...
bottlenecks:
  app1: saturated, queue_growing (root cause)
```

```python
import json
from engine.core.simulator import simulate

arch = json.load(open("examples/first_experiment.json"))
result = simulate(arch, {"duration_s": 120, "seed": 42})
print(result["summary"]["latency_ms"]["p99"], result["bottlenecks"][0]["component_id"])
```

The CLI also provides `validate`, `replicate` (confidence intervals over several seeds), `cost` and
`analyse`.

### Configuration

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | SQLite file | SQLAlchemy URL, e.g. `postgresql+psycopg://…` |
| `ARCHSIM_SECRET_KEY` | generated, stored in `.archsim_secret` | Token signing key |
| `ARCHSIM_MAX_CONCURRENT_RUNS` | `4` | Simulation worker concurrency |
| `ARCHSIM_WORKER_MODE` | `process` | `process`, or `thread` for tests |
| `ANTHROPIC_API_KEY` | — | Enables the Claude assistant |
| `ARCHSIM_ASSISTANT_MODEL` | `claude-opus-5-5` | Assistant model |
| `ARCHSIM_ALLOW_REAL_EXECUTION` | `1` locally, `0` in Compose | Server-wide switch for real execution |
| `ARCHSIM_ALLOWED_IMAGES` | common images | Container image allow-list for the Docker and Kubernetes adapters |
| `ARCHSIM_K8S_NAMESPACES` | `archsim` | Namespace allow-list for the Kubernetes adapter |
| `ARCHSIM_OTLP_ENDPOINT` | — (`http://jaeger:4318` in Compose) | OpenTelemetry collector for trace export |

## Validation

A simulator is only useful if it is right, so the tests check behaviour against known results, not
just that code runs. `make test` runs 52 Python tests and the TypeScript typecheck.

| Check | Result |
|---|---|
| M/M/1 queue at ρ = 0.8 | Mean response time matches *W = 1/(μ − λ)* = 50 ms |
| Closed-loop users | Throughput obeys the response-time law *X = N / (R + Z)* |
| Saturation knee (3 app servers × 8 workers) | p99 is **60 ms at 1,000 req/s** and **3.8 s at 1,200 req/s**; throughput levels off near 1,120 req/s |
| Recommend → apply → re-run | The suggested scale-out cuts p99 by **more than 5×** on the same seed |
| Cache-aside at 90% hit ratio | About 90% fewer database reads |
| Parallel agents | Latency follows the critical path: about half of sequential |
| Failure handling | The load balancer routes around a crashed backend; the system recovers; circuit breakers open; Kafka consumer lag is detected when consumers fall behind |
| LLM serving | TTFT rises with prompt length; models are checked to fit in GPU memory |
| Prefix caching / speculative decoding | 80% prefix hits cut TTFT by more than half; speculative decoding cuts TPOT by more than 20% |
| Semantic cache | A 60% hit ratio removes 60% of model calls (±6%) |
| Rate limiting | A 100 req/s token bucket admits 100 req/s (±10%) of a 300 req/s offered load |
| Batch vs online inference | A scheduled batch job on the same GPU raises online latency by more than 1.5× and overruns its schedule |
| Every component type | All 136 types validate, simulate and price in a minimal architecture; every accelerator serves its default model |
| Reproducibility | The same seed gives identical results |
| API end to end | Auth, versioning, worker runs, WebSocket progress, assistant → apply → compare, real-execution approval gate |
| Security | Inline secrets rejected; container and Kubernetes isolation settings checked |

The engine runs well ahead of real time. 120 s of virtual time at 1,000 req/s takes about 5 s on a
laptop.

## Limitations

ArchSim AI is explicit about what its numbers mean:

- **The GPU model is analytical.** It captures the right behaviour (batching, KV pressure, prefill vs
  decode), but absolute numbers are uncalibrated until its efficiency factors are fitted to real
  measurements. The vLLM adapter collects those measurements.
- **Prices are reference points.** Catalogue prices are illustrative; override them per project for
  real budgeting.
- **Workers run on one host.** Simulations run in local worker processes. Redis is provisioned for a
  future distributed queue.

## Project structure

```text
engine/        Simulation engine: graph model, workloads, resources, 136 component plugins,
               agents, GPU inference, failures, metrics, economics, analysis, CLI
adapters/      Real-execution adapters and the measure-then-simulate runner
apps/api/      FastAPI backend: one package per domain module
apps/web/      React frontend: one folder per product area
challenges/    Graded scenarios
data/          Versioned hardware, model and pricing catalogues
examples/      Template architectures as JSON
schemas/       Generated JSON Schemas
docs/          Architecture, design decisions, subsystem guides
```

## Documentation

| Document | Contents |
|---|---|
| [Architecture](docs/ARCHITECTURE.md) | System context, containers, engine internals, run lifecycle, data model, security, deployment |
| [Component catalogue](docs/COMPONENT_CATALOG.md) | All 136 component types, 20 accelerators and the model catalogue (generated) |
| [Design decisions](docs/DESIGN_DECISIONS.md) | 24 architecture decision records: context, alternatives, trade-offs |
| [Simulation engine](docs/simulation-engine.md) | Request lifecycle, contention, statistics, failures, GPU model |
| [Component development](docs/component-development.md) | How to write a new component plugin |
| [Hybrid execution](docs/hybrid-execution.md) | Adapters, settings and the measure-then-simulate workflow |
| [Economics model](docs/economics-model.md) | Cost, energy, PUE and carbon formulas |

## Development

```bash
make test        # pytest (engine, API, adapters) + TypeScript typecheck
make examples    # regenerate examples/ and schemas/ from the templates and models
make demo        # run the first experiment from the CLI
make up          # build and start the Docker Compose stack
make smoke       # end-to-end smoke test against http://localhost:8000
make down        # stop the stack (data is kept in the pgdata volume)
```
