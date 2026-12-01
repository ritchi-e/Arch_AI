# Simulation engine

Discrete-event simulation on SimPy. Virtual time jumps from event to event, so a 120 s run at
1,000 req/s finishes in seconds.

## Request lifecycle
`WorkloadGenerator` creates a `Request` (correlation id, op, sizes, tokens, region) and calls
`Simulation.run_request`. Each hop runs through `Simulation.call(edge, req)`:

1. circuit breaker check → 2. network traversal (latency + jitter + size/bandwidth + inter-region,
partitions, reliability) → 3. `target.invoke()` (availability, intrinsic errors, span) →
4. plugin `handle()` (acquire pool → service time → downstream calls) → 5. return traversal.

Per-edge timeouts wrap the attempt. When a timeout fires, the callee keeps consuming resources, as it would in reality.
Retries use exponential backoff with jitter. Parallel fan-out (`Simulation.parallel`) waits for every branch,
so latency follows the critical path.

## Contention
`engine/resources/pool.py` is a FIFO pool with dynamic capacity and bounded queues. It integrates
busy units and queue length exactly over time, which gives utilisation and Little's-law metrics. Blocking
services (`blocking_io=true`) hold a worker while they wait on dependencies, so saturation cascades
upstream. The bottleneck detector reports the upstream component as a *symptom* of the downstream one.

## Statistics
Distributions are constant, normal, lognormal (by mean and coefficient of variation), exponential,
uniform and empirical. Each component gets an independent seeded stream, so adding a node doesn't perturb
the others. Percentiles come from reservoirs (200k samples globally). A warm-up period is excluded.
`run_replications` reports means with Student-t 95% confidence intervals.

## Failures
`FailureSpec` kinds: crash, degrade (latency multiplier), capacity_loss, partition (edge or node) and
region_failure. Random failures are Poisson in virtual hours (`failure_rate_per_hour`) with
exponentially distributed outages (`mttr_s`). Load balancers detect failures through active health checks
and passive retry. Caches that fail fall back to the database. GPU replicas reload the model after recovery.

## GPU serving model (`engine/inference`)
Each replica (TP×PP GPUs) runs an iteration-level scheduler:
- Admission reserves input+output tokens of KV cache, and stops when KV or `max_num_seqs` is exhausted. That stall is counted as `kv_blocked_iterations`.
- A mixed iteration costs `max(memory, compute)`. Memory is the weights plus the active KV, divided by effective HBM bandwidth. Compute is the prefill tokens plus one token per decoding sequence, divided by effective FLOPS. Tensor parallelism adds an interconnect overhead.
- Stable batches jump several decode steps at once and wake early when new requests arrive.

Utilisation means batch-slot/KV occupancy. `gpu_busy` is the nvidia-smi-style busy fraction.
