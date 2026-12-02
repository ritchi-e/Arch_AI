# ArchSim AI — Design Decisions

This is the architecture decision record (ADR) log for ArchSim AI. Each entry gives the context, the
decision taken, the alternatives considered and the consequences, including the costs. Entries are
numbered in the order they were made and are not rewritten: a superseded decision gets a new entry
that refers back to it.

For the resulting system structure, see [ARCHITECTURE.md](ARCHITECTURE.md).

| # | Decision | Status |
|---|---|---|
| [ADR-001](#adr-001-discrete-event-simulation-as-the-core-method) | Discrete-event simulation as the core method | Accepted |
| [ADR-002](#adr-002-the-engine-is-a-dependency-free-library) | The engine is a dependency-free library | Accepted |
| [ADR-003](#adr-003-component-types-are-plugins-with-typed-schemas) | Component types are plugins with typed schemas | Accepted |
| [ADR-004](#adr-004-one-canonical-graph-model-and-immutable-versions) | One canonical graph model and immutable versions | Accepted |
| [ADR-005](#adr-005-seeded-per-component-random-streams) | Seeded per-component random streams | Accepted |
| [ADR-006](#adr-006-fastapi-modular-monolith) | FastAPI modular monolith | Accepted |
| [ADR-007](#adr-007-local-worker-processes-instead-of-a-distributed-task-queue) | Local worker processes instead of a distributed task queue | Accepted |
| [ADR-008](#adr-008-throttled-websocket-streaming-for-live-runs) | Throttled WebSocket streaming for live runs | Accepted |
| [ADR-009](#adr-009-relational-database-with-json-documents) | Relational database with JSON documents | Accepted |
| [ADR-010](#adr-010-analytical-gpu-serving-model-with-calibration-hooks) | Analytical GPU serving model with calibration hooks | Accepted |
| [ADR-011](#adr-011-measure-then-simulate-for-hybrid-execution) | Measure-then-simulate for hybrid execution | Accepted |
| [ADR-012](#adr-012-defence-in-depth-for-real-execution) | Defence in depth for real execution | Accepted |
| [ADR-013](#adr-013-tool-grounded-read-only-ai-assistant-with-an-offline-fallback) | Tool-grounded, read-only AI assistant with an offline fallback | Accepted |
| [ADR-014](#adr-014-recommendations-as-reviewable-json-patches) | Recommendations as reviewable JSON patches | Accepted |
| [ADR-015](#adr-015-root-cause-vs-symptom-bottleneck-attribution) | Root-cause vs symptom bottleneck attribution | Accepted |
| [ADR-016](#adr-016-label-the-source-of-every-number) | Label the source of every number | Accepted |
| [ADR-017](#adr-017-economics-is-separate-from-the-simulator) | Economics is separate from the simulator | Accepted |
| [ADR-018](#adr-018-react-flow-with-schema-driven-forms-and-split-state) | React Flow with schema-driven forms and split state | Accepted |
| [ADR-019](#adr-019-standard-library-authentication) | Standard-library authentication | Accepted |
| [ADR-020](#adr-020-reservoir-sampling-for-latency-percentiles) | Reservoir sampling for latency percentiles | Accepted |
| [ADR-021](#adr-021-catalogue-breadth-through-variants-with-a-base-type) | Catalogue breadth through variants with a base type | Accepted |
| [ADR-022](#adr-022-traffic-sources-are-plugins-too) | Traffic sources are plugins too | Accepted |
| [ADR-023](#adr-023-export-simulated-traces-as-opentelemetry) | Export simulated traces as OpenTelemetry | Accepted |
| [ADR-024](#adr-024-attribute-errors-to-the-component-that-raised-them) | Attribute errors to the component that raised them | Accepted |

---

## ADR-001: Discrete-event simulation as the core method

**Context.** The product has to show how a design behaves under load, failure and change: queueing,
tail latency, saturation cascades, retry storms, autoscaling lag, GPU batching. Users need answers in
seconds, for designs that do not exist yet.

**Decision.** Model architectures as a discrete-event simulation on SimPy. Requests are processes that
move through the graph in virtual time and compete for finite resource pools.

**Alternatives considered.**
- *Closed-form queueing models (M/M/c, Jackson networks).* These are instant and exact under their
  assumptions, but cannot represent timeouts, retries, circuit breakers, fan-out critical paths,
  non-Poisson traffic, failures over time or continuous batching.
- *Load-testing real deployments.* This gives real numbers, but needs the system to exist, costs
  money and time, and cannot easily explore "what if" designs. It is kept as an optional input
  instead (ADR-011).
- *A custom event loop.* This would avoid a dependency, but would rebuild what SimPy already provides
  and has tested.

**Consequences.**
- (+) Behaviour emerges from the mechanisms rather than from formulas, so emergent effects (cascades,
  retry amplification) appear naturally.
- (+) Virtual time is fast: 120 s at 1,000 req/s simulates in about 5 s.
- (+) Validated against queueing theory: an M/M/1 test confirms the engine matches *W = 1/(μ − λ)*.
- (−) Results are stochastic. This needs seeds, warm-up exclusion and replications with confidence
  intervals (ADR-005).
- (−) Pure-Python event processing limits the largest topologies at the highest request rates.

---

## ADR-002: The engine is a dependency-free library

**Context.** The simulator is the core intellectual property. It must be testable in isolation, usable
from scripts and notebooks, and safe to run in a separate process.

**Decision.** `engine/` depends only on SimPy, Pydantic and NetworkX, and never imports the API, UI,
assistant or adapters. Its public surface is `Simulation`, `simulate()`, `run_replications()` and the
CLI.

**Alternatives considered.** Building simulation logic inside API services, which is faster to start
but couples domain logic to HTTP, the database and auth.

**Consequences.**
- (+) The same input gives the same result from the CLI, a test, an API worker or a notebook.
- (+) Engine tests run in milliseconds to seconds without a database or server.
- (+) Worker processes import only the engine, which keeps spawn time and memory low.
- (−) Real execution has to be orchestrated from outside the engine. The engine only consumes
  measurements as derived distributions (ADR-011).

---

## ADR-003: Component types are plugins with typed schemas

**Context.** The catalogue covers 58 component types across traditional, AI, compute, network and
data-centre domains, and must keep growing. A simulator core with a `switch` on type names would
become impossible to maintain.

**Decision.** Every component type is a `ComponentModel` subclass registered in a registry. A plugin
declares:
- its metadata;
- a Pydantic `Config` model;
- its allowed incoming edge types;
- its behaviour (`handle()` as a SimPy generator);
- its resource pools and gauges;
- its failure hooks.

Close relatives are created with `variant()`. The Pydantic model produces a JSON Schema, which the
web application renders as a form.

**Alternatives considered.**
- *A single generic node with free-form properties.* Flexible, but unvalidated, and the behaviour
  lives somewhere else.
- *Hand-written UI forms for each type.* Too costly for 58 types, and they drift out of sync.

**Consequences.**
- (+) Adding a component is one Python class. The API catalogue, validation and UI forms follow
  automatically.
- (+) Edge-type rules live in one place. The backend validator and the canvas connection logic both
  use them.
- (−) Plugin authors need to understand SimPy generators. A component guide
  ([component-development.md](component-development.md)) reduces this cost.

---

## ADR-004: One canonical graph model and immutable versions

**Context.** The UI, API, database, engine, exported files and assistant all exchange architectures.
Experiments and comparisons are only meaningful if the exact design behind a result can be recovered.

**Decision.** A single Pydantic model (`Architecture`, `Component`, `Edge` with 12 typed edge kinds,
`WorkloadSource`, `FailureSpec`, `SimulationConfig`) is the contract everywhere. Its JSON Schemas are
generated into `schemas/`. Saving creates an immutable `architecture_versions` row. Activation moves a
pointer, and old versions are never modified.

**Alternatives considered.** Mutable architectures with an audit log. This is simpler to write, but a
run's inputs could change after the fact.

**Consequences.**
- (+) Every run points at an exact, hash-identified design. "Before vs after" comparisons are
  trustworthy.
- (+) Applying a recommendation is safe and reversible: it is just a new version.
- (−) Versions accumulate. This is acceptable because graphs are small JSON documents.

---

## ADR-005: Seeded per-component random streams

**Context.** Comparing two designs requires that differences come from the design, not from random
noise. With one shared random generator, adding a node changes the sequence of draws for every other
node.

**Decision.** Each component gets its own random stream, seeded from `"{run_seed}:{component_id}"`.
`run_replications` repeats runs with independent seeds and reports means with Student-t 95%
confidence intervals. A configurable warm-up period is excluded from statistics.

**Consequences.**
- (+) Common random numbers: two versions of a design see the same traffic, so their comparison has
  much lower variance.
- (+) Bit-for-bit reproducibility is enforced by a test.
- (−) Renaming a component changes its stream. This is documented behaviour.

---

## ADR-006: FastAPI modular monolith

**Context.** The backend covers auth, projects, architectures, workloads, simulations, economics, the
assistant and challenges. The team is small and the domain is still evolving.

**Decision.** One FastAPI application organised as domain modules (`auth`, `projects`,
`architectures`, `components`, `workloads`, `simulations`, `economics`, `assistant`, `challenges`).
Each module has its own router and service code and shares one database.

**Alternatives considered.** Microservices per domain. This gives independent scaling, but adds
network hops, distributed transactions, and deployment and observability overhead with no current
benefit.

**Consequences.**
- (+) One deployable unit, simple local development, transactional consistency.
- (+) The modules are already split along clean boundaries, so the simulation service is the obvious
  first candidate to extract.
- (−) The API and the run orchestrator scale together. CPU-heavy work is already moved out of the API
  process (ADR-007).

---

## ADR-007: Local worker processes instead of a distributed task queue

**Context.** Simulations are CPU-bound and may run for minutes. They must not block the API event loop,
must be cancellable and pausable, and must stream progress.

**Decision.** A `SimulationManager` starts each run in a `multiprocessing` worker using `spawn`, with a
concurrency limit (`ARCHSIM_MAX_CONCURRENT_RUNS`):
- progress and results come back over a `multiprocessing.Queue`;
- cancel and pause are inter-process `Event`s;
- a thread mode exists for tests.

**Alternatives considered.** Celery or RQ with Redis. These allow multi-host scaling and retries, but
need a broker and separate worker deployments, and add more work to stream progress and support pause.

**Consequences.**
- (+) No broker is needed for development or single-host deployments. The progress path is simple and
  fast.
- (+) Process isolation means a failing or long-running simulation cannot take the API down. Runs left
  over from a crash are marked failed on restart.
- (−) Capacity is limited to one host. Redis is already in Docker Compose so that the manager can
  later be backed by a distributed queue behind the same interface.

---

## ADR-008: Throttled WebSocket streaming for live runs

**Context.** Watching a system saturate live is central to the product. A simulation produces far more
events than a browser can render.

**Decision.** The worker emits one message per metrics window, at most four per second. Each message
carries aggregate gauges per component. A pump thread fans messages out to WebSocket subscribers and
persists them as metric rows. The canvas subscribes per node.

**Alternatives considered.**
- *Polling the REST API.* Simpler, but adds latency and wasted requests.
- *Server-sent events.* A good fit, but WebSockets were preferred so that later features can send
  controls back to the server.

**Consequences.**
- (+) Smooth live charts and node highlighting without overwhelming the browser.
- (+) The same windowed series powers the live view, the results page and the observability explorer.
- (−) Values finer than one window are visible only in sampled traces, not in the live stream.

---

## ADR-009: Relational database with JSON documents

**Context.** Graphs, configs and results are nested documents that are always read whole. Users,
projects, memberships, runs and metrics need relational integrity and queries.

**Decision.** Use SQLAlchemy 2 with relational tables for entities and query columns, and JSON
columns (`JSONB` on PostgreSQL) for graphs, configs and result payloads. Use PostgreSQL in deployment
and SQLite for zero-setup local development.

**Alternatives considered.**
- *A document database.* Natural for graphs, weaker for membership and permission joins.
- *Fully normalised nodes and edges tables.* Many joins to rebuild a graph that is always used whole.

**Consequences.**
- (+) One database, transactional writes, simple backups.
- (+) Local development needs no database server.
- (−) Querying inside result documents is limited. Per-window metrics are therefore stored as
  relational rows (`simulation_metrics`), and summaries are stored separately from the full result.

---

## ADR-010: Analytical GPU serving model with calibration hooks

**Context.** LLM serving latency depends on prefill vs decode, batch occupancy, KV-cache capacity and
parallelism. Simulating GPU kernels is far beyond scope, but a fixed "tokens per second" is too crude
to show batching or KV pressure.

**Decision.** Use an iteration-level continuous-batching scheduler per replica, whose step time comes
from a roofline: `max(memory time, compute time) × (1 + TP overhead) + step overhead`. KV-cache
admission reserves input plus output tokens. Expose calibration factors (`decode_efficiency`,
`prefill_mfu`) and capture TTFT/TPOT with the vLLM adapter so the factors can be fitted.

**Alternatives considered.**
- *Lookup tables of benchmark results.* Accurate only at the measured points, and do not extrapolate
  to new models or GPUs.
- *Cycle-accurate GPU simulation.* Far too slow and complex.

**Consequences.**
- (+) Shows the right shapes: TTFT grows with prompt length, throughput saturates with batch size,
  and requests stall on KV memory.
- (+) Works for any model and GPU in the catalogues.
- (−) Absolute numbers are **uncalibrated** until fitted. The product says so explicitly (ADR-016).

---

## ADR-011: Measure-then-simulate for hybrid execution

**Context.** Users want results grounded in their real services, but sending simulated production
traffic to real systems is unsafe and expensive. Coupling real wall-clock time to virtual time
(live co-simulation) is fragile.

**Decision.** Adapters exercise each real component at a bounded concurrency to collect measured
latency and error distributions. These become empirical service-time distributions in a derived
architecture, labelled `measured-derived`. The derived architecture is then simulated at the target
load.

**Alternatives considered.**
- *Live co-simulation*, where real calls happen inside simulation time. This mixes clocks, is
  non-reproducible and can overload real systems.
- *Replaying production traces only.* Useful, and supported for workloads, but it does not measure
  service behaviour.

**Consequences.**
- (+) Real behaviour feeds the model without exposing real systems to target-scale load.
- (+) Simulations stay reproducible, because the measurements are stored.
- (−) Behaviour that changes with load (for example a database that slows down when busy) is
  captured only at the measured concurrency. The UI states this boundary.

---

## ADR-012: Defence in depth for real execution

**Context.** Real execution runs code and sends traffic outside the simulator. The architecture JSON
is user-supplied and may be shared or exported.

**Decision.** Layer independent controls:
1. A server-wide switch: `ARCHSIM_ALLOW_REAL_EXECUTION`.
2. Explicit approval on each run: `approved_real_execution=true`.
3. No secrets in designs. Settings reference environment-variable names (`*_env`), and inline
   credentials are detected and rejected.
4. Runtime isolation:
   - *Docker:* image allow-list; CPU, memory and PID limits; read-only root; dropped capabilities;
     `no-new-privileges`; localhost-only ports.
   - *Kubernetes:* namespace allow-list that always refuses system namespaces; non-root pods; no
     service-account token; cleanup on shutdown.
   - *Ray:* only calls an existing deployment and never submits code.
5. Timeouts and bounded concurrency on every adapter call.

**Consequences.**
- (+) No single mistake turns a shared design file into credential leakage or arbitrary code
  execution.
- (−) Users must set environment variables and allow-lists before using real execution. This friction
  is intended.

---

## ADR-013: Tool-grounded, read-only AI assistant with an offline fallback

**Context.** An assistant that explains bottlenecks and proposes changes is valuable, but language
models can invent numbers and could change user work without permission.

**Decision.**
- The assistant runs a tool loop on the backend over controlled, permission-scoped, read-only tools:
  - architecture and validation;
  - simulation summaries, component metrics and bottlenecks;
  - costs and run comparison;
  - recommendations and experiment drafts.
- The system prompt requires every claim to come from tool output, labelled **Observed**,
  **Estimate**, **Hypothesis** or **Suggested change**.
- It uses Claude (`claude-opus-5-5`, configurable) with adaptive thinking.
- Without credentials, a deterministic analyst uses the same tools to produce the same structure.

**Alternatives considered.**
- *Sending the whole result to the model in one prompt.* Large and expensive, and the model cannot
  look up details it needs.
- *Giving the model write tools.* Faster for users, but it removes human review of design changes.

**Consequences.**
- (+) Answers are traceable to data, and users can tell measurement from speculation.
- (+) The feature works in CI, offline and in air-gapped deployments.
- (+) The backend owns the tool loop, so tools can query internal platform data directly.
- (−) Quality without credentials is limited to the rule-based analysis.

---

## ADR-014: Recommendations as reviewable JSON patches

**Context.** Advice such as "scale the app tier" is easy to agree with and hard to verify. Users need
to see exactly what will change and confirm that it helps.

**Decision.** The advisor emits each recommendation with its problem, evidence, expected effect, cost
impact and a JSON patch built from `set_config`, `add_node`, `remove_node`, `add_edge`,
`remove_edge` and `set_edge_config` operations. Applying it creates a new architecture
version (ADR-004). Experiments can then run the old and new versions on the same seed (ADR-005) and
compare them. Capacity recommendations size to the 95th-percentile load window, not the average.

**Consequences.**
- (+) Every change is explicit, can be reviewed as a diff, and can be reverted.
- (+) The "recommend → apply → re-run → compare" loop is covered by an end-to-end test, which shows a
  greater than 5× p99 improvement on the validation scenario.
- (−) The rule set limits the advisor's coverage. New rules are cheap to add.

---

## ADR-015: Root-cause vs symptom bottleneck attribution

**Context.** In a blocking architecture, a saturated database makes the application tier look
saturated too, because its workers are all waiting. Naive "highest utilisation" analysis points at
the wrong component.

**Decision.** Bottleneck detection combines:
- utilisation;
- queue growth (the slope of the queue length over time);
- latency attribution (queue time vs service time for each component);
- the dependency graph.

When an upstream component is saturated mainly because it waits on a saturated downstream component,
the upstream one is reported as a *symptom* of the downstream *root cause*.

**Consequences.**
- (+) Recommendations target the real constraint. Scaling the symptom is a classic and expensive
  mistake.
- (−) The attribution uses heuristics, with thresholds that may need tuning for unusual topologies.

---

## ADR-016: Label the source of every number

**Context.** A simulator that looks precise invites over-trust. Mixing modelled, measured and
catalogue-derived numbers without labels would mislead users.

**Decision.**
- Every component result carries a provenance label: `simulated`, `measured` or `measured-derived`.
- Cost outputs are labelled as estimates and record the catalogue versions they used.
- The GPU model is documented as uncalibrated until fitted.
- The assistant must state which kind of number it is quoting (ADR-013).

**Consequences.**
- (+) Users and reviewers can tell where each number came from.
- (−) Results carry more labels, which is the cost of honesty.

---

## ADR-017: Economics is separate from the simulator

**Context.** Cost questions (cloud vs self-hosted, energy, carbon, cost per token) change much more
often than the performance model, and some can be answered without running a simulation.

**Decision.** `engine/economics/calculator.py` is a pure function of:
- an architecture;
- an optional simulation result (utilisation, tokens, requests, replica-seconds);
- explicit assumptions (PUE, tariff, amortisation, discounts, carbon intensity);
- a versioned catalogue with per-project overrides.

**Consequences.**
- (+) Costs can be recalculated instantly under new assumptions without re-running the simulation.
- (+) Using utilisation in the energy model connects performance decisions to power and carbon.
- (−) Catalogue prices are illustrative reference values and must be overridden for real budgeting.

---

## ADR-018: React Flow with schema-driven forms and split state

**Context.** The Studio has to edit large graphs, show live per-node metrics during runs and stay
consistent with the backend's rules.

**Decision.**
- Use React Flow (`@xyflow/react`) for the canvas.
- Generate inspector forms from each plugin's JSON Schema.
- Split state by lifetime:
  - *TanStack Query* for server data;
  - a *Zustand* studio store for editing state;
  - a *Zustand* simulation store for live gauges, which nodes subscribe to individually.
- Infer the edge type on connect and validate it with the same incoming-edge rules as the backend.

**Alternatives considered.** A single global store for everything. Simpler, but every live metric
update would re-render the whole graph.

**Consequences.**
- (+) Live runs update only the nodes whose metrics changed.
- (+) New component types need no frontend code.
- (−) The rules are written twice: once in the TypeScript connection check and once in the backend
  validator. Both read the same rules from the catalogue API, and the backend validator is always the
  final authority.

---

## ADR-019: Standard-library authentication

**Context.** The platform needs accounts and project roles. Early versions are self-hosted, and an
external identity provider must not be required.

**Decision.**
- Hash passwords with `hashlib.scrypt` (N = 2¹⁴, r = 8, p = 1, 16-byte salt).
- Issue compact HMAC-SHA256-signed bearer tokens with expiry.
- Read the signing secret from `ARCHSIM_SECRET_KEY`, or generate it once and store it in a file with
  mode 0600.
- Authorise with project roles: owner, editor, viewer.

**Alternatives considered.**
- *A JWT library.* This adds a dependency and algorithm-selection pitfalls for the same result.
- *OAuth/OIDC.* The right choice for enterprise use, and it can be added in front later.

**Consequences.**
- (+) No external dependency, no setup, and a small surface to audit.
- (−) There is no token revocation list yet; tokens expire based on their TTL. SSO is future work.

---

## ADR-020: Reservoir sampling for latency percentiles

**Context.** Long, high-rate runs produce millions of latency samples. Storing all of them costs
memory, while streaming sketches complicate exact small-run results and testing.

**Decision.** Use reservoir sampling, with up to 200,000 samples for the global latency distribution
and smaller reservoirs for each component, together with exact counters and sums. Percentiles use
linear interpolation over the reservoir.

**Alternatives considered.** t-digest or HDR histograms, which give better accuracy in the extreme
tail at fixed memory but add a dependency and approximate even small runs.

**Consequences.**
- (+) Small runs are exact, large runs use bounded memory, and the code has no dependencies.
- (−) p99.9 and higher percentiles on very long runs carry sampling error. Replications with
  confidence intervals (ADR-005) are the recommended way to report them.

---

## ADR-021: Catalogue breadth through variants with a base type

**Context.** The goal is a catalogue covering every common building block, from MongoDB and Pulsar to
TPU slices, GB200 racks and renewable PPAs: 136 types and growing. Writing a behaviour model for
each would multiply code and tests. Meanwhile, analysis code (economics, the advisor, the validator, the
canvas) needs to know that a TPU slice *is* a GPU server and that MongoDB *is* a database.

**Decision.** Most types are **variants**: `variant(base, type, …)` registers a subclass of a core
behaviour model with product-specific defaults, a palette group and optional default failure
behaviour (for example spot-instance preemption). Each variant records its `base_type`. All analysis
code dispatches on `registry.kind_of(type)` rather than type names. New behaviour models are written
only for mechanics nothing else covers (rate limiting, semantic caching, third-party APIs, scheduled
jobs, human review, payload-scaled inference).

**Alternatives considered.**
- *One class per product.* Maximum fidelity, but mostly duplicated code that drifts apart.
- *A generic node with a `flavour` field.* Little code, but no typed schemas or discoverable defaults.

**Consequences.**
- (+) Adding a product is a few lines. It immediately has a typed form, validation, economics,
  advisor rules, a palette entry and generated documentation ([COMPONENT_CATALOG.md](COMPONENT_CATALOG.md)).
- (+) A test simulates and prices every registered type, so a new variant cannot silently break.
- (−) Variant defaults are planning reference points, not benchmarks. The catalogue says so, and the
  real-execution adapters exist to replace them with measurements.

---

## ADR-022: Traffic sources are plugins too

**Context.** Not all load comes from users. ETL jobs, RAG ingestion, nightly batch inference and
backfills hit the same databases and GPUs on a schedule, and their contention with online traffic is
often the real production problem.

**Decision.** A plugin can declare `is_source = True` and generate its own work: `ScheduledJobModel`
runs batches of items every interval with bounded parallelism, through its outgoing edges. The
validator treats sources like clients for reachability, so an architecture made only of jobs is valid.
Job items are tracked as component work, not user requests, so they never distort user-facing
latency percentiles. Runs that outlast their interval are reported as overruns.

**Consequences.**
- (+) "Batch inference slows down online chat" and "the nightly ETL overloads the warehouse" are
  first-class, testable scenarios.
- (−) Job items do not appear in the global request series. They are visible per component.

---

## ADR-023: Export simulated traces as OpenTelemetry

**Context.** Engineers already read traces in Jaeger, Tempo or Honeycomb. A simulator with its own
trace viewer alone asks them to learn another tool, and keeps simulated and real traces apart.

**Decision.** Sampled request traces are converted to OTLP/JSON (`engine/metrics/otlp.py`):
- each component becomes a `service.name`, so backends draw the architecture as a service graph;
- span parents are reconstructed from time containment;
- deterministic trace ids are derived from the run and the correlation id;
- every span carries `archsim.provenance = simulated`.

The API serves the document and can push it to an operator-configured collector, never a URL from the
request. The HTTP adapter sends W3C `traceparent` headers, so a real service's own spans share ArchSim's
trace ids. The platform also exposes Prometheus metrics, and an optional Compose profile provisions
Prometheus, Grafana and Jaeger.

**Alternatives considered.** Instrumenting the engine with the OpenTelemetry SDK. That would trace the
*simulator's* execution in wall-clock time, not the simulated system in virtual time.

**Consequences.**
- (+) Simulated and real traces can be compared in the same tool.
- (−) Spans are sampled (`trace_sample_rate`) to bound memory. Rare paths may need a higher rate.

---

## ADR-024: Attribute errors to the component that raised them

**Context.** When a rate limiter rejects a request, the error propagates through every caller: the
gateway, the WAF and the client all record a failed call. Flagging all of them as error sources hides
the one that matters.

**Decision.** `ComponentModel.invoke` counts `errors_originated` only when the `SimError` was raised by
the component itself. Bottleneck analysis flags `error_source` from that count, while the total error
rate is still reported as evidence.

**Consequences.**
- (+) The analysis names the rate limiter or the throttling payment provider, not everything upstream
  of it.
- (−) A component that fails *because* a dependency is slow, through its own timeout, is still the
  originator. That is intended: its timeout setting is part of the problem.

