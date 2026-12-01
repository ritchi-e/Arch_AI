# Architecture

```
apps/web (React, React Flow, Zustand, TanStack Query)
   │  REST /api/v1  +  WebSocket /ws/simulations/{id}
apps/api (FastAPI modular monolith: auth, projects, architectures, workloads,
          simulations, economics, assistant, challenges)
   │  submits runs to ──► worker processes (spawn) ──► engine/ (pure Python, SimPy)
   │                                                    └─► adapters/ (real execution, opt-in)
PostgreSQL (SQLite in dev)  ·  Redis (reserved for a distributed queue)
```

**Main principle:** `engine/` never imports the API, UI, assistant or adapters. The same `Architecture` +
`SimulationConfig` runs from a script, the CLI (`engine/cli.py`), the API worker or tests.

## Canonical model
`engine/graph/models.py` defines `Architecture` (G = (V, E)), `Component`, `Edge` (typed: http, rpc,
database_query, cache_access, message_publish/consume, inference, agent_handoff, tool_call,
data_transfer, storage_access, contains), `WorkloadSource`, `FailureSpec` and `SimulationConfig`.
`scripts/export_examples.py` exports the JSON Schemas to `schemas/`.

## Versioning and reproducibility
Every save creates an immutable `architecture_versions` row. A run stores its version, full config
snapshot, seed, engine version, catalogue versions and architecture hash. Applying a recommendation
creates a new version and never changes an existing one.

## Run lifecycle
`POST /simulations` validates the graph and stores the run as `queued`. The `SimulationManager` then
starts a worker process (up to `ARCHSIM_MAX_CONCURRENT_RUNS` at once). The worker streams throttled
progress (one message per metrics window, at most 4 per second) through a multiprocessing queue. A
pump thread relays it to WebSocket subscribers. When the run ends, it persists the results,
per-window metrics, events and rule-based recommendations. Pause, resume and cancel are
inter-process events. On restart, runs that were in flight are marked failed.

## Security
- scrypt password hashes; HMAC-signed bearer tokens; owner/editor/viewer project roles.
- Secrets never live in architecture JSON. Adapter settings reference env-var names (`*_env`), and inline secrets are rejected.
- Real execution needs `approved_real_execution=true` per run, and the server-side switch `ARCHSIM_ALLOW_REAL_EXECUTION`.
- Docker uses an image allow-list, CPU/memory/pid limits, a read-only root, dropped capabilities, no-new-privileges, and a localhost-only port.
