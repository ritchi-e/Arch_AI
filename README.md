# ArchSim AI

An AI-native system design and infrastructure simulator. Design an architecture visually, from user
traffic to GPU clusters and data-centre power. Then simulate it, inject failures, compare versions,
price it, and ask an assistant why it behaves the way it does.

> The objective is an environment where architecture decisions have observable, measurable and
> explainable consequences.

## Quick start

```bash
make setup      # python venv + web deps
make api        # http://127.0.0.1:8000  (API, simulations run in worker processes)
make web        # http://localhost:5173  (UI, proxies to the API)
```

Or everything in containers (PostgreSQL + Redis + API serving the built UI):

```bash
docker compose --profile build build web && docker compose up --build
```

Run a simulation with no API or UI (the engine is independent):

```bash
.venv/bin/python -m engine.cli run examples/first_experiment.json --rps 1500 --duration 60
.venv/bin/python -m engine.cli replicate examples/first_experiment.json -n 5
```

```python
from engine.core.simulator import simulate
result = simulate(arch_dict, {"duration_s": 60, "workloads": [{"pattern": {"type": "ramp", "rps": 100, "peak_rps": 2000}}]})
```

Set `ANTHROPIC_API_KEY` (or sign in with `ant auth login`) to use the Claude-backed assistant
(`claude-opus-5-5`, tool calling over the platform's analysis APIs). Without credentials the
assistant falls back to a deterministic analyst built on the same tools.

## What's in the box

| Module | Where | What it does |
|---|---|---|
| Architecture Studio | `apps/web/src/architecture` | React Flow canvas, 58 component types in 5 categories, typed config forms generated from plugin schemas, validated connections, grouping into regions/zones/racks, import/export, immutable versions |
| Workload Generator | `engine/workloads` | Open-loop (constant, ramp, step, spike, periodic, random, flash crowd, custom series, NHPP via thinning), closed-loop users with think time, trace replay, AI token distributions, geographic mix |
| Simulation Engine | `engine/core` | SimPy discrete-event engine in virtual time; resource pools with dynamic capacity; network model; timeouts, retries, circuit breakers; autoscaling; correlation IDs and sampled traces; seeded and reproducible; replications with 95% CIs |
| AI & agents | `engine/agents`, `engine/components/ai.py` | Agents (model calls + tool calls with context growth), orchestrators (sequential, parallel critical path, supervisor, hierarchical, conditional), model routers, RAG pipelines, hosted LLMs with rate limits |
| GPU serving | `engine/inference` | Continuous batching scheduler, prefill/decode roofline, KV-cache admission, tensor/pipeline parallelism, model loading, TTFT/TPOT, capacity planning |
| Economics | `engine/economics` | Cloud vs self-hosted, GPU rental/capex, PUE, tariffs, carbon, cost per request / per 1M tokens / per completed workflow |
| Observability | `apps/web/src/observability` | Per-window series for every component; click a series to locate the component on the architecture |
| Assistant | `apps/api/app/assistant`, `engine/analysis` | Review (single points of failure, anti-patterns), bottleneck root-cause attribution, recommendations with patches, experiments; observed vs estimate vs hypothesis |
| Hybrid execution | `adapters/` | HTTP, Redis, PostgreSQL, Docker, Kubernetes, Ray Serve, LangGraph and vLLM adapters; measure-then-simulate |
| Challenges | `challenges/` | Six graded scenarios with goals, scoring and a leaderboard |

## Validation

`make test` runs 28 tests. Among them:

- An **M/M/1 queue** matches theory (W = 1/(μ−λ) = 50 ms at ρ = 0.8, within 12%).
- **Closed-loop users** obey the interactive response-time law (X = N/(R+Z)).
- **Parallel agents** take the critical path (≈ half of sequential).
- A **90% cache hit ratio** removes about 90% of database reads.
- **Scaling recommendations**, applied as a patch, cut p99 by more than 5× on the same seed.
- **Failures and recovery**: the load balancer routes around a crashed backend, circuit breakers open, and Kafka consumer lag builds up.
- **The API end to end**: auth, versioning, worker runs, WebSocket progress, assistant → apply → re-run → compare, challenges, and the approval gate for real execution.

## Honesty about models

Simulated numbers are model outputs. GPU performance comes from an analytical roofline with
calibration factors (`decode_efficiency`, `prefill_mfu`) and is **uncalibrated** until you fit those
factors to measurements (the vLLM adapter collects TTFT/TPOT). Catalogue prices are illustrative
reference points and can be overridden per project. Results and reports say which numbers are
simulated, measured or measured-derived, and recommendations label their effects as estimates.

See `docs/` for the architecture, engine internals, component plugin guide, hybrid execution and the
economics model.
