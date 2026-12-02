# ArchSim AI — System Architecture

This document describes how ArchSim AI is built: its parts, how they depend on each other, how data
moves through them, and why the boundaries sit where they do. The reasoning behind each significant
choice is recorded separately in [DESIGN_DECISIONS.md](DESIGN_DECISIONS.md).

---

## Contents

1. [Purpose and scope](#1-purpose-and-scope)
2. [Architectural principles](#2-architectural-principles)
3. [System context](#3-system-context)
4. [Container view](#4-container-view)
5. [Repository layout](#5-repository-layout)
6. [Simulation engine](#6-simulation-engine)
7. [Backend API](#7-backend-api)
8. [Simulation run lifecycle](#8-simulation-run-lifecycle)
9. [AI Engineering Assistant](#9-ai-engineering-assistant)
10. [Hybrid and real execution](#10-hybrid-and-real-execution)
11. [Web application](#11-web-application)
12. [Data model](#12-data-model)
13. [Security model](#13-security-model)
14. [Reproducibility and provenance](#14-reproducibility-and-provenance)
15. [Deployment](#15-deployment)
16. [Quality and verification](#16-quality-and-verification)
17. [Extension points](#17-extension-points)
18. [Known limitations](#18-known-limitations)

---

## 1. Purpose and scope

ArchSim AI is a system design and infrastructure simulator. A user draws an architecture, from
clients and load balancers to agent workflows, GPU inference clusters and data-centre power. The user
then drives it with a workload, injects failures and reads back the latency, throughput, saturation,
cost, energy and carbon that the design implies.

The system has four jobs:

| Job | Delivered by |
|---|---|
| Describe an architecture precisely | Typed graph model, component plugin catalogue, visual studio |
| Predict how it behaves under load and failure | Discrete-event simulation engine |
| Explain the result and propose changes | Bottleneck attribution, rule-based advisor, AI assistant |
| Ground predictions in reality where possible | Real-execution adapters (measure, then simulate) |

## 2. Architectural principles

1. **The engine is a library, not a service.** `engine/` depends only on SimPy, Pydantic and
   NetworkX. It never imports the API, the UI, the assistant or the adapters. The same input produces
   the same result from a script, the CLI, an API worker or a test.
2. **The core knows nothing about specific component types.** Every component type is a plugin. The
   simulator never branches on a type name, so a new component never requires a change to the core.
3. **One canonical model.** A single Pydantic graph model (`engine/graph/models.py`) is the contract
   between the UI, the API, the database, the engine and exported files. JSON Schemas generated from it
   are committed under `schemas/`.
4. **Results are reproducible and their sources are labelled.** Every run is seeded and records what
   produced it. Every number is labelled *simulated*, *measured* or *measured-derived*.
5. **Nothing changes without an explicit step.** Saved versions are immutable. Recommendations and the
   assistant never edit an architecture; applying a change creates a new version. Calls to real
   systems need explicit approval for each run.
6. **Start as a monolith with clean seams.** The backend is a modular monolith. Each module has a
   clear boundary, so it can be split out later without redesigning the system.

## 3. System context

```mermaid
flowchart LR
    user([Engineer / learner])
    subgraph ArchSim AI
        web[Web application]
        api[Backend API]
    end
    claude[(Anthropic Claude API)]
    real[(User-owned systems<br/>HTTP · Redis · PostgreSQL · Docker<br/>Kubernetes · Ray Serve · LangGraph · vLLM)]

    user -- browser --> web
    web -- REST + WebSocket --> api
    api -- optional: assistant tool loop --> claude
    api -- optional, approved per run --> real
```

Both external dependencies are optional. Without Anthropic credentials, the assistant falls back to a
deterministic analyst built on the same tools. Real systems are contacted only when the operator
enables real execution and the user approves a specific run.

## 4. Container view

```mermaid
flowchart TB
    subgraph Browser
        SPA["React SPA<br/>React Flow · Zustand · TanStack Query · Recharts"]
    end

    subgraph API["FastAPI modular monolith"]
        direction TB
        routers["Routers<br/>auth · projects · architectures · components · workloads<br/>simulations · economics · assistant · challenges"]
        mgr["SimulationManager<br/>queue · concurrency limit · pause/resume/cancel"]
        pump["Progress pump thread"]
        ws["WebSocket hub"]
        asst["Assistant service<br/>tool loop / offline analyst"]
    end

    subgraph Workers["Worker processes (spawn)"]
        engine["engine/<br/>SimPy discrete-event core"]
        adapters["adapters/<br/>real execution (opt-in)"]
    end

    db[("PostgreSQL<br/>(SQLite in development)")]

    SPA -- "REST /api/v1" --> routers
    SPA <-- "WS /ws/simulations/{id}" --> ws
    routers --> mgr
    mgr -- "spawn + args" --> engine
    engine -- "progress / result via mp.Queue" --> pump
    pump --> ws
    pump -- persist --> db
    routers <--> db
    asst --> routers
    engine -.-> adapters
```

| Container | Technology | Responsibility |
|---|---|---|
| Web application | React 18, TypeScript, Vite, @xyflow/react, Zustand, TanStack Query, Recharts | Design canvas, run control, live charts, results, economics, assistant chat |
| Backend API | FastAPI, SQLAlchemy 2, Pydantic v2 | Auth, persistence, versioning, run orchestration, streaming, assistant, economics |
| Worker processes | `multiprocessing` (spawn) | Run simulations in isolation from the request path |
| Simulation engine | Python, SimPy, NetworkX | Discrete-event model of the architecture |
| Adapters | httpx, redis-py, psycopg, Docker/kubectl CLIs | Measure real components |
| Database | PostgreSQL 17 (SQLite for local development) | Projects, versions, runs, metrics, conversations, catalogues |

## 5. Repository layout

```text
archsim/
├── engine/                  Simulation engine (pure Python, no web dependencies)
│   ├── graph/               Canonical model, validator, graph traversal
│   ├── workloads/           Distributions and traffic generators
│   ├── resources/           Resource pools and the network model
│   ├── core/                Simulator, request context, replications
│   ├── components/          Plugin base class, registry, 136 component types
│   ├── agents/              Agent and orchestrator behaviour
│   ├── inference/           LLM profiles, GPU roofline, continuous-batching scheduler
│   ├── failures/            Failure injection and recovery
│   ├── metrics/             Collector, windowed series, percentiles
│   ├── economics/           Cost, energy and carbon calculator
│   ├── analysis/            Bottleneck attribution, advisor, patches, comparison
│   ├── catalog.py           Hardware, pricing and model catalogues
│   ├── templates.py         Starter architectures
│   ├── cli.py               Command-line interface
│   └── tests/
├── adapters/                Real-execution adapters and the hybrid runner
├── apps/
│   ├── api/app/             FastAPI application, one package per domain module
│   └── web/src/             React application, one folder per product area
├── challenges/              Graded scenarios (beginner, intermediate, advanced)
├── data/                    Versioned catalogues: GPUs, LLM profiles, cloud pricing
├── examples/                Exported template architectures (JSON)
├── schemas/                 Generated JSON Schemas for the canonical model and components
├── infrastructure/          Dockerfiles and database initialisation
├── scripts/                 Code generation (examples and schemas)
└── docs/                    Architecture, design decisions and subsystem guides
```

## 6. Simulation engine

The engine models an architecture as a directed graph *G = (V, E)*. Components are vertices and typed
interactions are edges. Requests are SimPy processes that move through this graph in virtual time.

### 6.1 Internal structure

```mermaid
flowchart LR
    subgraph Input
        A[Architecture]
        C[SimulationConfig]
    end
    V[Validator] --> S
    A --> V
    C --> S[Simulation]
    S --> WG[Workload generators]
    S --> REG[Component registry]
    REG --> P[Component plugins]
    P --> RP[Resource pools]
    S --> NET[Network model]
    S --> FI[Failure injector]
    S --> AS[Autoscaler]
    S --> MC[Metrics collector]
    MC --> BA[Bottleneck attribution]
    BA --> R[Result]
    MC --> R
```

| Module | Responsibility |
|---|---|
| `graph/models.py` | `Architecture`, `Component`, `Edge` (12 edge types), `WorkloadSource`, `FailureSpec`, `SimulationConfig` |
| `graph/validator.py` | Structural and semantic checks: unknown types, illegal edge types, synchronous cycles, missing entry points, configuration errors, model–GPU fit |
| `workloads/` | Constant, ramp, step, spike, periodic, random, flash-crowd and custom patterns (non-homogeneous Poisson by thinning); closed-loop users with think time; trace replay; token-length distributions; k6 export of any workload (`k6.py`) |
| `resources/pool.py` | FIFO pool with dynamic capacity and bounded queue. Busy units and queue length are integrated exactly over time. |
| `resources/network.py` | Per-edge latency, jitter, bandwidth, reliability, partitions, inter-region delay |
| `core/simulator.py` | Request execution, call semantics (timeouts, retries with back-off, circuit breakers), parallel fan-out, progress callbacks |
| `components/` | `ComponentModel` base class and the plugin registry: 51 traditional, 36 AI, 19 compute, 14 network and 16 data-centre types. Most are *variants* of a core behaviour model with a recorded `base_type` (ADR-021); `extended.py` adds rate limiting, semantic caching, third-party APIs, scheduled jobs, human review and payload-scaled inference. See [COMPONENT_CATALOG.md](COMPONENT_CATALOG.md) |
| `inference/` | Model memory and FLOP profiles, prefill/decode roofline, iteration-level continuous batching with KV-cache admission, tensor/pipeline parallelism |
| `agents/` | Agents (model calls plus tool calls, with context growth) and orchestrators (sequential, parallel, supervisor, hierarchical, conditional) |
| `failures/` | Scheduled and random (MTBF/MTTR) crash, degrade, capacity-loss, partition and region failures |
| `metrics/` | Per-component counters, windowed time series, reservoir percentiles, latency attribution, sampled traces, OTLP export (`otlp.py`) |
| `analysis/` | Bottleneck detection with root-cause vs symptom attribution, rule-based recommendations as JSON patches, experiment drafting, run comparison |
| `economics/` | Cloud and self-hosted cost, PUE-adjusted energy, carbon, unit economics |

### 6.2 Request path

Each hop goes through `Simulation.call(edge, request)`:

```mermaid
sequenceDiagram
    participant Caller
    participant Sim as Simulation.call
    participant CB as Circuit breaker
    participant Net as Network
    participant T as Target.invoke
    participant H as Plugin.handle

    Caller->>Sim: call(edge, req)
    Sim->>CB: allow?
    alt breaker open
        CB-->>Caller: fail fast
    end
    loop attempts (retries with exponential back-off + jitter)
        Sim->>Net: traverse (latency, jitter, size/bandwidth, region, partition)
        Sim->>T: invoke under per-edge timeout
        T->>H: availability, intrinsic errors, span
        H->>H: acquire pool → service time → downstream calls
        H-->>Sim: response
        Sim->>Net: return traversal
    end
    Sim-->>Caller: result or SimError
```

Three behaviours make the model realistic:

* **Timeouts do not free the callee.** Abandoned work keeps holding its resources, as it would in a
  real system, so retry storms amplify load correctly.
* **Blocking I/O holds workers.** A service configured with `blocking_io` keeps its worker while it
  waits on dependencies. Saturation in a database therefore propagates upstream. The bottleneck
  analysis reports the upstream service as a *symptom* and the database as the *root cause*.
* **Parallel fan-out follows the critical path.** `Simulation.parallel` waits for all branches, so
  the latency is the slowest branch, not the sum of all branches.

### 6.3 GPU and LLM serving model

Each inference replica (TP × PP GPUs) runs an iteration-level scheduler:

* **Admission.** A request reserves KV-cache capacity for its input plus output tokens, and waits
  when KV memory or `max_num_seqs` is exhausted. These stalls are counted as `kv_blocked_iterations`.
* **Iteration cost.** `max(t_memory, t_compute) × (1 + tp_overhead) + step_overhead`, where:
  * `t_memory` is weights plus active KV, divided by effective HBM bandwidth;
  * `t_compute` is prefill tokens plus one token per decoding sequence, divided by effective FLOPS.
* **Efficiency.** Stable batches advance several decode steps in one event, capped at 0.5 s of
  virtual time, and wake early when a new request arrives.
* **Outputs.** TTFT, TPOT, tokens per second, batch occupancy, KV utilisation, and an
  nvidia-smi-style `gpu_busy` gauge.

This model is analytical. It exposes calibration factors (`decode_efficiency`, `prefill_mfu`) that
can be fitted to measurements from the vLLM adapter.

### 6.4 Performance

The engine processes events, not wall-clock time. On a laptop (Apple Silicon, Python 3.15), the
six-component validation architecture simulates 120 s of virtual time at 1,000 req/s in about
5 s of wall time (≈ 24× real time) and at 500 req/s in about 2 s (≈ 50×).

## 7. Backend API

The backend is a FastAPI modular monolith. Each domain module owns its router, its service logic and
its slice of the schema:

| Module | Path prefix | Responsibility |
|---|---|---|
| `auth` | `/api/v1/auth` | Registration, login, current user |
| `projects` | `/api/v1/projects` | Projects and membership (owner / editor / viewer) |
| `architectures` | `/api/v1/architectures`, `/api/v1/projects/{id}/architectures` | CRUD, validation, immutable versions, activation, duplication, export, templates |
| `components` | `/api/v1/components` | Plugin catalogue and per-type JSON Schemas |
| `workloads` | `/api/v1/workloads` | Saved workloads, pattern templates, rate previews |
| `simulations` | `/api/v1/simulations` | Submit, pause, resume, cancel, results, metrics, events, costs, recommendations, Markdown reports, comparison |
| — (WebSocket) | `/ws/simulations/{id}` | `simulation.started/progress/completed/error`, `component.metrics`, `component.overloaded/failed/recovered` and batched `request.completed`; late subscribers get the current state first |
| — (metrics) | `/metrics` | Prometheus exposition: runs by status, workers, WebSocket subscribers, API traffic |
| `economics` | `/api/v1/economics` | Catalogues, cost estimates, GPU capacity estimates, GPU comparison |
| `assistant` | `/api/v1/assistant` | Conversations, run analysis, applying recommendations, running experiments |
| `challenges` | `/api/v1/challenges` | Scenarios, attempts, scoring, leaderboard |

Interactive OpenAPI documentation is served at `/docs` while the API is running.

## 8. Simulation run lifecycle

```mermaid
sequenceDiagram
    autonumber
    participant UI as Web app
    participant API as FastAPI
    participant M as SimulationManager
    participant W as Worker process
    participant P as Pump thread
    participant DB as Database

    UI->>API: POST /simulations (architecture version, config)
    API->>API: validate graph, check permissions and approval
    API->>DB: insert run (status = queued, seed, hashes, versions)
    API->>M: submit(run)
    API-->>UI: 202 Accepted {id}
    UI->>API: open WS /ws/simulations/{id}
    M->>W: spawn (respecting ARCHSIM_MAX_CONCURRENT_RUNS)
    loop each metrics window (≤ 4 messages/s)
        W-->>P: progress + window metrics (mp.Queue)
        P-->>UI: broadcast over WebSocket
    end
    W-->>P: final result
    P->>DB: persist result, metrics rows, events, recommendations
    P-->>UI: status = completed
```

* **Isolation.** Simulations never run on the event loop or in a request thread. A run that crashes
  or uses a lot of CPU cannot take the API down.
* **Control.** Pause, resume and cancel are implemented as inter-process events that the worker
  checks between simulation steps.
* **Recovery.** On startup, runs left `running` by a previous process are marked `failed`.
* **Test mode.** `ARCHSIM_WORKER_MODE=thread` runs workers in threads for fast, deterministic tests.

## 9. AI Engineering Assistant

```mermaid
flowchart LR
    Q[User question] --> S{Anthropic<br/>credentials?}
    S -- yes --> L["Claude tool loop<br/>claude-opus-5-5 · adaptive thinking"]
    S -- no --> O[Deterministic offline analyst]
    L <--> T
    O --> T
    T["Controlled tools<br/>get_architecture · validate_architecture · list_simulations<br/>get_simulation_summary · get_component_metrics · get_bottlenecks<br/>get_cost_breakdown · compare_simulations<br/>propose_architecture_changes · create_experiment"]
    T --> DB[(Project data)]
    L --> A[Answer labelled<br/>Observed · Estimate · Hypothesis · Suggested change]
    O --> A
    A --> R[Recommendation card]
    R -- user clicks Apply --> NV[New architecture version]
```

* **Grounded in tool output.** Every tool reads project data, scoped to the user's permissions.
  The system prompt requires each claim to come from tool output, and requires each claim to be
  labelled as **Observed**, **Estimate**, **Hypothesis** or **Suggested change**.
* **Read-only by construction.** No tool writes to the architecture. Changes are delivered as
  recommendations carrying a JSON patch. The user applies a patch explicitly, which creates a new
  version.
* **Works offline.** Without credentials, the same tools feed a deterministic analyst, so the
  feature works in development, CI and air-gapped deployments.
* **Model configuration.** The model is set by `ARCHSIM_ASSISTANT_MODEL` (default `claude-opus-5-5`).
  Requests use adaptive thinking, high effort and server-side fallback for refusals. The loop runs on
  the backend because its tools are internal platform APIs.

## 10. Hybrid and real execution

Hybrid mode uses a **measure-then-simulate** approach:

```mermaid
flowchart LR
    A[Architecture with<br/>execution_mode = real] --> G{Approved for this run<br/>and allowed by server?}
    G -- no --> X[Rejected]
    G -- yes --> D[Adapter.deploy]
    D --> E["Adapter.execute × N<br/>(bounded concurrency, timeouts)"]
    E --> M[Measurements<br/>latency · errors · TTFT · TPOT]
    M --> DR["Derived architecture<br/>empirical service-time distributions<br/>provenance = measured-derived"]
    DR --> SIM[Discrete-event simulation at target load]
    D -.-> SD[Adapter.shutdown + cleanup]
```

Real components are measured at a safe, bounded concurrency. Their measured latency distributions
then replace the modelled ones, and the simulation extrapolates to the target load. Results show
which components were measured and which were modelled.

| Adapter | Measures |
|---|---|
| `http` | Any HTTP endpoint (propagates W3C `traceparent`, so the service's own traces join ArchSim's) |
| `redis` | GET/SET round-trips |
| `postgres` | Read and write queries |
| `docker` | An allow-listed image, started in an isolated container |
| `kubernetes` | An allow-listed image deployed to an allowed namespace, or an existing Service |
| `ray` | An existing Ray Serve deployment (never submits code) |
| `kafka` | Produce latency or produce→consume round trip on a dedicated test topic |
| `langgraph` | A LangGraph assistant run |
| `vllm` | Streaming completions: TTFT, TPOT, token counts |

## 11. Web application

| Area | Folder | Highlights |
|---|---|---|
| Architecture Studio | `src/architecture` | React Flow canvas, grouped and searchable palette of 136 components, schema-driven inspector forms, edge types inferred and validated on connect, grouping into regions, zones and racks, immutable versions, import/export |
| Simulation Lab | `src/simulation` | Workload and failure configuration, live WebSocket charts, overloaded nodes highlighted on the canvas, results, traces, comparison, Markdown reports |
| Observability | `src/observability` | Metric explorer over every component's windowed series, heat-mapped mini canvas |
| AI Infrastructure | `src/ai` | GPU capacity estimator and GPU comparison |
| Economics | `src/economics` | Cloud vs self-hosted, energy, PUE, carbon, unit economics |
| Assistant | `src/assistant` | Chat with recommendation cards and one-click apply |
| Challenges | `src/challenges` | Graded scenarios and leaderboard |

State is split by lifetime:

* **Server state** (projects, versions, runs) lives in TanStack Query.
* **Editor state** (nodes, edges, selection, dirty flag) lives in a Zustand studio store.
* **Live run state** (per-component gauges from the WebSocket) lives in a Zustand simulation store
  that canvas nodes subscribe to individually, so live updates do not re-render the whole graph.

Configuration forms are generated from each plugin's JSON Schema (`SchemaForm.tsx`), so adding a
component in Python makes it fully editable in the UI with no frontend change.

## 12. Data model

```mermaid
erDiagram
    users ||--o{ project_members : has
    projects ||--o{ project_members : has
    projects ||--o{ architectures : contains
    architectures ||--o{ architecture_versions : "immutable history"
    projects ||--o{ workloads : defines
    architecture_versions ||--o{ simulation_runs : "simulated as"
    simulation_runs ||--|| simulation_results : produces
    simulation_runs ||--o{ simulation_metrics : "windowed series"
    simulation_runs ||--o{ simulation_events : logs
    simulation_runs ||--o{ recommendations : yields
    projects ||--o{ assistant_conversations : has
    assistant_conversations ||--o{ assistant_messages : contains
    users ||--o{ challenge_attempts : makes
```

Reference tables `component_catalog`, `hardware_catalog`, `cloud_pricing` and `energy_pricing` are
seeded from the versioned files in `data/`. Graphs, configs and results are stored as JSON (`JSONB` on
PostgreSQL). They are documents that are always read whole. Everything that is filtered or plotted (status,
timestamps, ownership, per-window metrics, events) is stored in relational columns or rows.

## 13. Security model

| Concern | Control |
|---|---|
| Passwords | scrypt (N = 2¹⁴, r = 8, p = 1) with a per-user salt; constant-time comparison |
| Sessions | HMAC-SHA256-signed bearer tokens with expiry; the secret comes from `ARCHSIM_SECRET_KEY` or a generated file with mode 0600 |
| Authorisation | Per-project roles: owner, editor, viewer. Each router checks membership. Assistant tools are scoped to the caller's project. |
| Secrets in designs | Adapter settings may only reference environment-variable *names* (`*_env`). Inline credentials are detected and rejected. |
| Real execution | Server switch `ARCHSIM_ALLOW_REAL_EXECUTION`, plus `approved_real_execution=true` on each run |
| Containers | Image allow-list; CPU, memory and PID limits; read-only root; all capabilities dropped; `no-new-privileges`; port bound to localhost only |
| Kubernetes | Namespace allow-list (system namespaces always refused); non-root, read-only, no service-account token, capabilities dropped; all created resources deleted on shutdown |
| AI changes | The assistant has no write tools. Changes require an explicit apply, which creates a new version. |

## 14. Reproducibility and provenance

Every run stores:

* the architecture version and a content hash;
* the full simulation config and seed;
* the engine version;
* the catalogue versions used for pricing and hardware.

Each component draws from its own random stream, derived from the run seed and the component id.
Adding or removing a component therefore does not change the random draws of any other component,
which keeps before/after comparisons fair. `run_replications` repeats a run with independent seeds
and reports means with Student-t 95% confidence intervals.

## 15. Deployment

| Mode | Command | Notes |
|---|---|---|
| Local development | `make api` and `make web` | SQLite, hot reload, Vite dev server proxying `/api` and `/ws` |
| Containers | `docker compose up --build` | One multi-stage image (Node build → Python runtime, non-root user, health check) serving the API and the SPA on port 8000, plus PostgreSQL 17 (JSONB) and Redis 7. Real execution is off by default. |
| Observability profile | `docker compose --profile observability up -d` | Adds Prometheus (scraping `/metrics`), Grafana with provisioned data sources and a platform dashboard, and Jaeger receiving OTLP traces exported from simulation runs |
| Headless | `python -m engine.cli …` or `from engine.core.simulator import simulate` | No API, UI or database |

`scripts/smoke_test.py <base-url>` checks any deployment end to end: health, the bundled UI, registration,
the catalogue, a worker-run simulation followed over WebSocket, persisted results and metrics,
recommendations, economics, the assistant, challenges and the Markdown report.

Configuration is read from environment variables (`DATABASE_URL`, `ARCHSIM_SECRET_KEY`,
`ARCHSIM_WORKER_MODE`, `ARCHSIM_MAX_CONCURRENT_RUNS`, `ARCHSIM_ALLOW_REAL_EXECUTION`,
`ARCHSIM_ASSISTANT_MODEL`, `ANTHROPIC_API_KEY`, `ARCHSIM_ALLOWED_IMAGES`, `ARCHSIM_K8S_NAMESPACES`,
`ARCHSIM_OTLP_ENDPOINT`).

## 16. Quality and verification

The test suite (`make test`) covers the engine, the API and the adapters, and also typechecks the
frontend. The engine tests check behaviour against known results, not just that code runs:

| Test | What it shows |
|---|---|
| M/M/1 queue | Mean response time matches *W = 1/(μ − λ)* at ρ = 0.8 |
| Closed-loop users | Throughput obeys the interactive response-time law *X = N / (R + Z)* |
| Saturation and capacity | Overload produces tail-latency growth, and the recommended scale-out cuts p99 by more than 5× on the same seed |
| Cache | A 90% hit ratio removes about 90% of database reads |
| Agents | Parallel agents take the critical path, about half the sequential latency |
| Failures | A load balancer routes around a crashed backend; the system recovers; circuit breakers open; Kafka consumer lag is detected |
| GPU | Longer contexts raise latency; memory fit is checked |
| Reproducibility | The same seed gives identical results |
| API end to end | Auth → versioning → worker run → WebSocket progress → assistant → apply → re-run → compare; the real-execution approval gate |
| Adapters | Measure-then-simulate, secret handling, Docker and Kubernetes isolation settings |

## 17. Extension points

| To add | Do this | Guide |
|---|---|---|
| A component type | Subclass `ComponentModel` (or call `variant()`), declare a Pydantic `Config` and allowed incoming edges, and implement `handle()` | [component-development.md](component-development.md) |
| A real-execution adapter | Subclass `ExecutionAdapter` and register it with `@register_adapter` | [hybrid-execution.md](hybrid-execution.md) |
| A workload pattern | Add a pattern to `engine/workloads/generator.py` | [simulation-engine.md](simulation-engine.md) |
| Hardware or pricing | Edit the versioned catalogues in `data/`, or apply overrides per project | [economics-model.md](economics-model.md) |
| A challenge | Add a JSON scenario under `challenges/<level>/` | — |
| An assistant tool | Add a spec and handler in `apps/api/app/assistant/tools.py` | — |

## 18. Known limitations

* **GPU numbers are uncalibrated.** They come from an analytical model until its calibration factors
  are fitted to real measurements.
* **Prices are reference points.** Catalogue prices are illustrative and can be overridden per project.
* **Single-node workers.** Simulations run in local worker processes. Redis is provisioned in Docker
  Compose for a future distributed queue but is not used yet (see ADR-007).
* **Python speed.** The engine processes events in pure Python. Very large topologies at very high
  request rates trade wall-clock time for fidelity.
