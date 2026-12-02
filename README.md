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
![Tests](https://img.shields.io/badge/tests-33_passing-2EA44F)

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
A React Flow canvas with **58 component types** in five categories:
- *traditional:* load balancers, databases, caches, queues;
- *AI:* LLMs, agents, orchestrators, model routers, vector stores, RAG pipelines;
- *compute:* VMs, containers, GPU nodes, serverless;
- *network:* regions, zones, CDN, VPN;
- *data centre:* racks, power, cooling, UPS.

Every component's configuration form is generated from its typed schema. Connections are typed
(HTTP, RPC, database query, inference, agent handoff, tool call, …) and validated as you draw them.
Saved versions are immutable and can be duplicated, exported and imported.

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
  tool calls and growing context windows.
- **LLM serving:** a continuous-batching scheduler with KV-cache admission, a prefill/decode roofline,
  and tensor/pipeline parallelism. Reports TTFT, TPOT and tokens per second.
- **Capacity planner:** the cheapest GPU configuration that meets a target load.

### Economics, energy and carbon
- Cloud rental vs self-hosted capex.
- PUE, electricity tariffs, idle vs loaded power, and carbon intensity.
- Unit economics: cost per request, per million tokens and per completed agent workflow.

### Observability
Windowed time series for every component, latency attribution (queueing vs service time), sampled
request traces, and a metric explorer linked to a heat-mapped view of the architecture.

### AI Engineering Assistant
Uses Claude with tool calling over the platform's own analysis APIs. Answers are labelled
**Observed**, **Estimate**, **Hypothesis** or **Suggested change**, so measurement is never mixed with
speculation. The assistant cannot edit your design: it proposes changes, and you apply them as a new
version. Without an API key, a deterministic analyst uses the same tools.

### Hybrid execution
Optional adapters measure real components: HTTP, Redis, PostgreSQL, Docker, Kubernetes, Ray Serve,
LangGraph and vLLM. The measured latency distributions then replace modelled ones, and the simulation
extrapolates to the target load. Every result is labelled *simulated*, *measured* or
*measured-derived*.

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
**[DESIGN_DECISIONS.md](docs/DESIGN_DECISIONS.md)** for the 20 architecture decision records behind it.

### Tech stack

| Layer | Technologies |
|---|---|
| Simulation | Python 3.11+, SimPy, Pydantic v2, NetworkX |
| Backend | FastAPI, SQLAlchemy 2, PostgreSQL 17 (SQLite in development), WebSockets, multiprocessing workers |
| Frontend | React 18, TypeScript, Vite, @xyflow/react (React Flow), Zustand, TanStack Query, Recharts |
| AI | Anthropic Claude (tool calling, adaptive thinking), deterministic offline fallback |
| Real execution | httpx, redis-py, psycopg, Docker, kubectl |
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

## Validation

A simulator is only useful if it is right, so the tests check behaviour against known results, not
just that code runs. `make test` runs 33 Python tests and the TypeScript typecheck.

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
engine/        Simulation engine: graph model, workloads, resources, 58 component plugins,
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
| [Design decisions](docs/DESIGN_DECISIONS.md) | 20 architecture decision records: context, alternatives, trade-offs |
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
