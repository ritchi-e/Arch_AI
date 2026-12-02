"""Deterministic architecture analysis: review, recommendations, experiments, comparisons.

This is the evidence layer used by the AI Engineering Assistant. Every output
separates:

* ``observed``   - facts read from the architecture or a simulation run
* ``estimate``   - model-based projections (queueing arithmetic, catalogue prices)
* ``hypothesis`` - plausible explanations not directly measured
* ``change``     - a concrete, reviewable patch

It never fabricates measurements: expected effects are labelled estimates and
come with an experiment to validate them.
"""
from __future__ import annotations

import math
from typing import Any

from engine.catalog import Catalog, default_catalog
from engine.components import registry
from engine.graph.models import Architecture, EdgeType
from engine.graph.traversal import dependents, resolve_regions
from engine.graph.validator import validate_architecture

SERVICE_LIKE = {"app_server", "microservice", "api_gateway", "reverse_proxy", "cpu_instance", "virtual_machine",
                "container", "memory_instance", "distributed_workers", "search_engine", "guardrail_service",
                "evaluation_service", "reranker", "dns"}
DB_TYPES = {"postgres", "sql_database", "nosql_database"}
GPU_TYPES = {"gpu_server", "inference_server", "gpu_instance"}
K = registry.kind_of


def _cfg(arch: Architecture, nid: str):
    n = arch.node(nid)
    return registry.get(n.type).parse_config(n.config)


def _uid(prefix: str, arch: Architecture) -> str:
    ids = {n.id for n in arch.nodes} | {e.id for e in arch.edges}
    i = 1
    while f"{prefix}-{i}" in ids:
        i += 1
    return f"{prefix}-{i}"


# ---------------------------------------------------------------------------
# Architecture review (no simulation required)
# ---------------------------------------------------------------------------


def review_architecture(arch: Architecture, catalog: Catalog | None = None) -> list[dict[str, Any]]:
    cat = catalog or default_catalog()
    out: list[dict[str, Any]] = []
    rep = validate_architecture(arch, cat, for_simulation=True)
    for i in rep.errors:
        out.append({"kind": "error", "code": i.code, "severity": "high", "node_id": i.node_id, "edge_id": i.edge_id,
                    "observed": i.message})
    for i in rep.warnings:
        out.append({"kind": "warning", "code": i.code, "severity": "medium", "node_id": i.node_id,
                    "edge_id": i.edge_id, "observed": i.message})
    if rep.errors:
        return out
    clients = [n for n in arch.nodes if n.type == "client"]
    for n in arch.nodes:
        cls = registry.get(n.type)
        if not cls.request_path or n.type == "client":
            continue
        cfg = cls.parse_config(n.config)
        deps = dependents(arch, n.id)
        if not deps:
            continue
        label = f"{cls.label} '{n.name or n.id}'"
        single = None
        if K(n.type) in SERVICE_LIKE | {"load_balancer", "redis", "vector_db"} and getattr(cfg, "replicas", 2) == 1:
            single = f"{label} runs a single replica"
        elif K(n.type) in DB_TYPES and cfg.read_replicas == 0:
            single = f"{label} has no replica / standby"
        elif K(n.type) in ("kafka", "rabbitmq") and cfg.brokers < 3:
            single = f"{label} has {cfg.brokers} broker(s); fewer than 3 cannot tolerate a broker loss with RF=3"
        elif K(n.type) in GPU_TYPES:
            from engine.inference.model_profiles import build_profile
            p = build_profile(cat, cfg.model, cfg.gpu_model, cfg.gpu_count, cfg.tensor_parallel,
                              cfg.pipeline_parallel, cfg.precision)
            if p.replicas <= 1:
                single = f"{label} serves {cfg.model} from a single model replica"
        if single:
            # redundancy across parallel siblings (e.g. 3 app servers behind an LB) removes the SPOF
            parents = [e.source for e in arch.in_edges(n.id)]
            siblings = {e.target for p in parents for e in arch.out_edges(p)
                        if arch.node(e.target).type == n.type and e.target != n.id}
            if siblings and all(K(arch.node(p).type) in ("load_balancer", "load_balancing_network", "inference_gateway",
                                                       "model_router") for p in parents):
                continue
            sev = "low" if K(n.type) == "redis" else "high"
            out.append({"kind": "single_point_of_failure", "code": "spof", "severity": sev, "node_id": n.id,
                        "observed": f"{single}; {len(deps)} upstream component(s) depend on it.",
                        "hypothesis": "A crash of this component interrupts every request path through it.",
                        "suggested_change": "Add redundancy and validate with a failure-injection experiment."})
    # read-heavy without cache
    for n in arch.nodes:
        if K(n.type) in DB_TYPES:
            callers = [e.source for e in arch.in_edges(n.id)]
            has_cache = any(any(e.type == EdgeType.cache_access for e in arch.out_edges(c)) for c in callers)
            if callers and not has_cache:
                out.append({"kind": "opportunity", "code": "no_cache", "severity": "medium", "node_id": n.id,
                            "observed": f"No cache in front of '{n.name or n.id}' on any calling service.",
                            "hypothesis": "With a read-heavy workload a cache would absorb most reads.",
                            "suggested_change": "Add a Redis cache with cache_access edges from the callers."})
    # timeouts on synchronous dependencies
    for e in arch.edges:
        if e.type in (EdgeType.database_query, EdgeType.inference, EdgeType.http, EdgeType.rpc) and not e.config.timeout_ms:
            src = arch.node(e.source)
            if K(src.type) in SERVICE_LIKE and _cfg(arch, src.id).blocking_io:
                out.append({"kind": "resilience", "code": "no_timeout", "severity": "low", "edge_id": e.id,
                            "node_id": e.source,
                            "observed": f"Blocking call {e.source} -> {e.target} has no timeout.",
                            "hypothesis": "If the dependency slows down, upstream workers stay occupied and "
                                          "saturation cascades upstream.",
                            "suggested_change": "Set timeout_ms and a circuit breaker on this edge."})
    # synchronous services calling LLMs
    for e in arch.edges:
        src, tgt = arch.node(e.source), arch.node(e.target)
        if K(src.type) in SERVICE_LIKE and K(tgt.type) in ("llm", "multimodal_llm", "agent_orchestrator", "ai_agent") \
                and _cfg(arch, src.id).blocking_io:
            out.append({"kind": "anti_pattern", "code": "blocking_llm_call", "severity": "medium", "node_id": src.id,
                        "observed": f"'{src.name or src.id}' holds a worker thread while waiting on "
                                    f"'{tgt.name or tgt.id}' (seconds-long calls).",
                        "suggested_change": "Use non-blocking I/O, or hand work to a queue and workers."})
    regions = {r for r in resolve_regions(arch).values() if r}
    if clients and len(regions) <= 1:
        out.append({"kind": "info", "code": "single_region", "severity": "low",
                    "observed": f"All components are in {next(iter(regions)) if regions else 'one (unspecified) region'}.",
                    "hypothesis": "A regional outage would take down the whole system."})
    return out


# ---------------------------------------------------------------------------
# Recommendations from simulation results
# ---------------------------------------------------------------------------


def _rec(rid: str, problem: str, evidence: dict, change: str, patch: list, effect: str, cost: str,
         confidence: str, assumptions: list[str], component: str | None, kind: str) -> dict[str, Any]:
    return {"id": rid, "type": kind, "component_id": component, "problem": problem, "evidence": evidence,
            "suggested_change": change, "patch": patch, "expected_effect": {"label": "estimate", "text": effect},
            "cost_implication": cost, "confidence": confidence, "assumptions": assumptions,
            "experiment": {"description": "Re-run the same workload and seed on a new architecture version with "
                                          "this patch and compare p95/p99, throughput, error rate and cost.",
                           "patch": patch}}


def recommend(arch: Architecture, result: dict[str, Any], catalog: Catalog | None = None) -> list[dict[str, Any]]:
    cat = catalog or default_catalog()
    recs: list[dict[str, Any]] = []
    comps = result["components"]
    summary = result["summary"]
    seen: set[str] = set()
    dur = result["run"]["duration_s"]

    for b in result.get("bottlenecks", []):
        cid = b["component_id"]
        if cid in seen or b.get("likely_symptom_of"):
            continue
        n = arch.node(cid)
        c = comps[cid]
        cfg = _cfg(arch, cid)
        ev = dict(b["evidence"], arrivals_rps=round(c["arrivals"] / dur, 2),
                  throughput_rps=round(c["throughput_rps"], 2))
        name = n.name or cid
        if K(n.type) in SERVICE_LIKE and ({"saturated", "queue_growing", "queueing_dominates_latency"} & set(b["reasons"])):
            seen.add(cid)
            workers = cfg.replicas * cfg.workers_per_replica
            # offered load in busy-workers: arrival rate x time a worker is held
            held_s = c["latency_ms"]["mean"] / 1000 if cfg.blocking_io else max(1e-6, c["latency_contribution_ms"]["service"] / 1000)
            hold = max(held_s - c["queue_wait_ms"]["mean"] / 1000, 1e-4)
            series = result["timeseries"]["components"].get(cid, {}).get("rps", [])
            ts = result["timeseries"]["t"]
            warm = result["run"]["warmup_s"]
            post = [v for t, v in zip(ts, series) if t > warm]
            # size for the busiest 5% of windows, not the average (ramps and spikes)
            peak_rps = sorted(post)[int(len(post) * 0.95)] if post else c["arrivals"] / dur
            offered = max(c["arrivals"] / dur, peak_rps) * hold
            need = max(cfg.replicas + 1, math.ceil(offered / 0.7 / cfg.workers_per_replica))
            spec = cat.instances.get(cfg.instance_type, {})
            delta_cost = (need - cfg.replicas) * spec.get("price_per_hour", 0)
            recs.append(_rec(
                f"scale-{cid}", f"{name} is saturated (avg utilisation {c['utilisation_avg']:.0%}, queue peak "
                f"{c['queue_peak']:.0f}).", dict(ev, workers=workers, peak_arrivals_rps=round(peak_rps, 1),
                                                 offered_busy_workers_estimate=round(offered, 1)),
                f"Increase {name} replicas from {cfg.replicas} to {need} (or enable autoscaling with max {need + 2}).",
                [{"op": "set_config", "node_id": cid, "path": "replicas", "value": need}],
                f"Peak offered load is ~{offered:.0f} busy workers vs {workers} available; {need} replicas targets ~70% "
                f"utilisation, which should remove most of its queueing delay "
                f"({c['queue_wait_ms']['p95']:.0f} ms p95 observed).",
                f"+${delta_cost:.2f}/h (+${delta_cost * 730:,.0f}/month) at catalogue prices.",
                "high" if "saturated" in b["reasons"] else "medium",
                ["Service time per request stays constant as replicas are added",
                 "Downstream dependencies have headroom (check the new run)"], cid, "scale_out"))
        elif K(n.type) in DB_TYPES and ({"saturated", "queue_growing", "queueing_dominates_latency", "high_utilisation"}
                                    & set(b["reasons"])):
            seen.add(cid)
            reads, writes = c["counters"].get("reads", 0), c["counters"].get("writes", 0)
            read_share = reads / (reads + writes) if reads + writes else 0
            callers = [e.source for e in arch.in_edges(cid)]
            caches = {e.target for cl in callers for e in arch.out_edges(cl) if e.type == EdgeType.cache_access}
            ev = dict(ev, read_share=round(read_share, 3))
            if read_share >= 0.6 and not caches:
                rid = _uid("redis", arch)
                patch: list[dict] = [{"op": "add_node", "node": {"id": rid, "type": "redis", "name": "Redis cache",
                                                                 "config": {"hit_ratio": 0.8}}}]
                for cl in callers:
                    patch.append({"op": "add_edge", "edge": {"id": _uid(f"e-{cl}-cache", arch), "source": cl,
                                                             "target": rid, "type": "cache_access",
                                                             "config": {"order": -1}}})
                recs.append(_rec(
                    f"cache-{cid}", f"{name} is the bottleneck and {read_share:.0%} of its queries are reads.", ev,
                    "Add a Redis cache (cache-aside) in front of the database for read paths.", patch,
                    f"At an assumed 80% hit ratio, database reads drop by ~80% (from {reads / dur:.0f}/s to "
                    f"~{reads / dur * 0.2:.0f}/s), lowering utilisation to roughly "
                    f"{c['utilisation_avg'] * (1 - 0.8 * read_share):.0%}.",
                    f"+${cat.instances.get('cache-16gb', {}).get('price_per_hour', 0):.2f}/h for a 16 GB cache node.",
                    "medium", ["80% hit ratio (depends on key popularity and TTL)", "Reads are cacheable"],
                    cid, "add_cache"))
            elif read_share >= 0.6:
                need = max(cfg.read_replicas + 1, math.ceil(c["utilisation_avg"] * read_share / 0.6))
                recs.append(_rec(
                    f"replicas-{cid}", f"{name} is saturated with a read-heavy mix ({read_share:.0%} reads).", ev,
                    f"Add read replicas ({cfg.read_replicas} -> {need}); also review cache hit ratio.",
                    [{"op": "set_config", "node_id": cid, "path": "read_replicas", "value": need}],
                    "Reads move to replica connection pools; primary handles writes only.",
                    f"+{need - cfg.read_replicas} x {cfg.instance_type}.", "medium",
                    [f"Replication lag (~{cfg.replica_lag_ms} ms) is acceptable for reads"], cid, "read_replicas"))
            else:
                new = cfg.max_connections * 2
                recs.append(_rec(
                    f"db-capacity-{cid}", f"{name} is saturated by a write-heavy mix ({1 - read_share:.0%} writes).", ev,
                    f"Scale the primary vertically (max_connections {cfg.max_connections} -> {new}) or shard writes.",
                    [{"op": "set_config", "node_id": cid, "path": "max_connections", "value": new}],
                    "Doubling concurrent query capacity roughly halves utilisation if CPU/IO scale with it.",
                    "Larger instance class (about 2x price).", "low",
                    ["The instance can sustain 2x concurrent queries (more CPU/IOPS)"], cid, "db_scale_up"))
        elif K(n.type) in GPU_TYPES and ({"saturated", "queue_growing", "kv_cache_bound", "queueing_dominates_latency"}
                                      & set(b["reasons"])):
            seen.add(cid)
            g = cat.gpus.get(cfg.gpu_model, {})
            if "kv_cache_bound" in b["reasons"] and cfg.precision == "bf16" and cfg.kv_cache_dtype == "bf16":
                recs.append(_rec(
                    f"fp8-{cid}", f"{name} is limited by KV-cache memory (admission blocked "
                    f"{b['evidence'].get('kv_blocked_iterations', 0)} iterations).", ev,
                    "Use an fp8 KV-cache (and optionally fp8 weights) to fit more concurrent sequences.",
                    [{"op": "set_config", "node_id": cid, "path": "kv_cache_dtype", "value": "fp8"}],
                    "Halving KV bytes per token roughly doubles the number of sequences that fit in memory.",
                    "No hardware cost; possible small quality impact.", "medium",
                    ["Model quality acceptable at fp8 KV-cache"], cid, "kv_cache"))
            new = cfg.gpu_count * 2
            recs.append(_rec(
                f"gpus-{cid}", f"{name} cannot keep up with inference demand.", ev,
                f"Double GPU capacity ({cfg.gpu_count} -> {new} x {cfg.gpu_model}).",
                [{"op": "set_config", "node_id": cid, "path": "gpu_count", "value": new}],
                "Twice the model replicas halves per-replica load; queueing should collapse if load < capacity.",
                f"+${cfg.gpu_count * g.get('rental_per_hour', 0):.2f}/h at rental prices.", "medium",
                ["Analytical GPU model (uncalibrated)", "Request mix unchanged"], cid, "add_gpus"))
        elif K(n.type) in ("kafka", "rabbitmq") and "consumer_lag_growing" in b["reasons"]:
            seen.add(cid)
            new_c = cfg.consumers * 2
            patch = [{"op": "set_config", "node_id": cid, "path": "consumers", "value": new_c}]
            if K(n.type) == "kafka" and new_c > cfg.partitions:
                patch.append({"op": "set_config", "node_id": cid, "path": "partitions", "value": new_c})
            recs.append(_rec(
                f"consumers-{cid}", f"Consumer lag on {name} grows continuously "
                f"({b['evidence'].get('consumer_lag_growth_per_s', 0)} msgs/s).", ev,
                f"Double consumers ({cfg.consumers} -> {new_c})" + (" and partitions" if len(patch) > 1 else "") +
                "; make sure the consuming service has matching worker capacity.", patch,
                "Consumption rate scales with consumers until the consumer service saturates.",
                "Consumer compute cost scales accordingly.", "medium",
                ["Consumers are the limiting factor, not the downstream service"], cid, "consumers"))
        elif K(n.type) in ("ai_agent", "agent_orchestrator") and "error_source" in b["reasons"] and \
                c["error_kinds"].get("timeout", 0):
            seen.add(cid)
            recs.append(_rec(
                f"timeout-{cid}", f"{name} executions time out ({c['error_kinds']['timeout']} timeouts).", ev,
                f"Raise the timeout ({cfg.timeout_s}s -> {cfg.timeout_s * 2:g}s) or reduce model calls per execution; "
                "investigate the inference queue first.",
                [{"op": "set_config", "node_id": cid, "path": "timeout_s", "value": cfg.timeout_s * 2}],
                "Fewer workflows fail; latency of slow workflows is unchanged.", "Retries no longer burn tokens.",
                "low", ["Timeouts are caused by slow but healthy dependencies"], cid, "timeout"))

    # hosted model rate limits
    for cid, c in comps.items():
        if c["error_kinds"].get("rate_limited") and cid not in seen:
            cfg = _cfg(arch, cid)
            if hasattr(cfg, "max_concurrency"):
                recs.append(_rec(
                    f"ratelimit-{cid}", f"{c['name']} rejected {c['error_kinds']['rate_limited']} requests "
                    "(rate/concurrency limit).", {"rate_limited": c["error_kinds"]["rate_limited"],
                                                   "utilisation_avg": round(c["utilisation_avg"], 3)},
                    f"Request a higher limit (max_concurrency {cfg.max_concurrency} -> {cfg.max_concurrency * 2}) or "
                    "route part of the traffic to a second provider/model.",
                    [{"op": "set_config", "node_id": cid, "path": "max_concurrency", "value": cfg.max_concurrency * 2}],
                    "Rejections should disappear if demand stays below the new limit.",
                    "No fixed cost; token spend rises with served requests.", "medium",
                    ["Provider grants the higher limit"], cid, "rate_limit"))

    # cost: expensive hosted model dominating spend
    counters = summary.get("counters", {})
    hosted_spend = {}
    for k, v in counters.items():
        if k.startswith("hosted_out:") or k.startswith("hosted_in:"):
            model = k.split(":", 1)[1]
            prof = cat.hosted_models.get(model, {})
            price = prof.get("output_price_per_m" if k.startswith("hosted_out") else "input_price_per_m", 0)
            hosted_spend[model] = hosted_spend.get(model, 0) + v * price / 1e6
    if hosted_spend:
        top, spend = max(hosted_spend.items(), key=lambda x: x[1])
        if top == "hosted-frontier" and spend > 0:
            llms = [n for n in arch.nodes if K(n.type) == "llm" and n.config.get("model", "hosted-balanced") == top]
            if llms:
                n = llms[0]
                recs.append(_rec(
                    f"router-{n.id}", f"'{top}' accounts for ${spend * 3600 / dur:,.2f}/h of token spend.",
                    {"spend_per_hour": round(spend * 3600 / dur, 2), "model": top},
                    "Introduce a model router that sends short/simple calls to 'hosted-small'.",
                    [{"op": "set_config", "node_id": n.id, "path": "model", "value": "hosted-balanced"}],
                    "Switching to a cheaper tier cuts token cost by ~3x at the risk of lower quality; a router keeps "
                    "the frontier model for hard calls.", "Lower variable cost.", "low",
                    ["Quality is acceptable on the cheaper tier for a share of traffic"], n.id, "model_routing"))
    # cost: idle GPUs
    for cid, c in comps.items():
        if c["type"] in GPU_TYPES and c["utilisation_avg"] < 0.25 and summary["error_rate"] < 0.01:
            cfg = _cfg(arch, cid)
            per = cfg.tensor_parallel * cfg.pipeline_parallel
            if cfg.gpu_count > per:
                new = max(per, (cfg.gpu_count // 2) // per * per)
                g = cat.gpus.get(cfg.gpu_model, {})
                recs.append(_rec(
                    f"rightsize-{cid}", f"{c['name']} GPUs are busy only {c['utilisation_avg']:.0%} of the time.",
                    {"utilisation_avg": round(c["utilisation_avg"], 3)},
                    f"Reduce GPU count {cfg.gpu_count} -> {new} (or consolidate models).",
                    [{"op": "set_config", "node_id": cid, "path": "gpu_count", "value": new}],
                    "Utilisation roughly doubles; check TTFT p95 stays within target.",
                    f"-${(cfg.gpu_count - new) * g.get('rental_per_hour', 0):.2f}/h.", "medium",
                    ["Traffic does not burst beyond the remaining capacity"], cid, "rightsize"))
    return recs


# ---------------------------------------------------------------------------
# Experiments and comparison
# ---------------------------------------------------------------------------


def generate_experiments(arch: Architecture, base_config: dict[str, Any] | None = None,
                         result: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    base = dict(base_config or {})
    dur = base.get("duration_s", 120)
    clients = [n for n in arch.nodes if n.type == "client"]
    base_rps = sum(float(n.config.get("rps", 100)) for n in clients) or 100
    if result:
        base_rps = max(1.0, result["summary"].get("offered_rps", base_rps))
    entry = clients[0].id if clients else None
    exps = [
        {"name": "Stress ramp to 5x", "kind": "stress",
         "description": f"Linear ramp from {base_rps:.0f} to {base_rps * 5:.0f} rps to find the saturation point.",
         "config": {**base, "duration_s": dur, "workloads": [{"id": "ramp", "entry_node": entry,
                    "pattern": {"type": "ramp", "rps": base_rps, "peak_rps": base_rps * 5}}]}},
        {"name": "Flash crowd", "kind": "stress",
         "description": "Sudden 10x surge decaying back to baseline; tests queueing, autoscaling and recovery.",
         "config": {**base, "duration_s": dur, "workloads": [{"id": "flash", "entry_node": entry,
                    "pattern": {"type": "flash_crowd", "rps": base_rps, "peak_rps": base_rps * 10,
                                "start_s": dur / 4, "duration_s": dur / 2}}]}},
        {"name": "Capacity steps", "kind": "capacity",
         "description": "Five load steps up to 4x to chart latency vs throughput.",
         "config": {**base, "duration_s": dur, "workloads": [{"id": "steps", "entry_node": entry,
                    "pattern": {"type": "step", "rps": base_rps, "peak_rps": base_rps * 4, "steps": 5}}]}},
    ]
    for f in review_architecture(arch):
        if f["kind"] == "single_point_of_failure":
            exps.append({"name": f"Crash {f['node_id']}", "kind": "failure",
                         "description": f"Crash '{f['node_id']}' for a third of the run and observe errors and recovery.",
                         "config": {**base, "duration_s": dur, "failures": [
                             {"kind": "crash", "target": f["node_id"], "at_s": dur / 3, "duration_s": dur / 3}]}})
    for n in arch.nodes:
        if K(n.type) in ("redis",):
            exps.append({"name": f"Cache outage ({n.id})", "kind": "failure",
                         "description": "Cache down: all reads fall through to the database.",
                         "config": {**base, "duration_s": dur, "failures": [
                             {"kind": "crash", "target": n.id, "at_s": dur / 3, "duration_s": dur / 3}]}})
        if K(n.type) in GPU_TYPES:
            exps.append({"name": f"Lose half of {n.id}", "kind": "failure",
                         "description": "Half the model replicas fail (GPU node loss) and reload after recovery.",
                         "config": {**base, "duration_s": dur, "failures": [
                             {"kind": "capacity_loss", "target": n.id, "capacity_fraction": 0.5,
                              "at_s": dur / 3, "duration_s": dur / 3}]}})
    regions = {r for r in resolve_regions(arch).values() if r}
    for r in sorted(regions):
        if len(regions) > 1:
            exps.append({"name": f"Region failure: {r}", "kind": "failure",
                         "description": f"Every component in {r} fails.",
                         "config": {**base, "duration_s": dur, "failures": [
                             {"kind": "region_failure", "region": r, "at_s": dur / 3, "duration_s": dur / 3}]}})
    if result:
        for rec in recommend(arch, result)[:3]:
            exps.append({"name": f"Validate: {rec['suggested_change'][:60]}", "kind": "comparison",
                         "description": "Same workload and seed on a patched architecture version.",
                         "config": {**base}, "patch": rec["patch"], "recommendation_id": rec["id"]})
    return exps


def _delta(a: float, b: float) -> dict[str, float | None]:
    return {"a": a, "b": b, "delta": b - a, "pct": ((b - a) / a * 100) if a else None}


def compare_results(a: dict[str, Any], b: dict[str, Any], cost_a: dict | None = None,
                    cost_b: dict | None = None) -> dict[str, Any]:
    sa, sb = a["summary"], b["summary"]
    out = {
        "throughput_rps": _delta(sa["throughput_rps"], sb["throughput_rps"]),
        "error_rate": _delta(sa["error_rate"], sb["error_rate"]),
        "latency_ms": {k: _delta(sa["latency_ms"][k], sb["latency_ms"][k]) for k in ("mean", "p50", "p95", "p99")},
        "components": {},
        "same_seed": a["run"]["seed"] == b["run"]["seed"],
        "same_workload": a["run"]["workloads"] == b["run"]["workloads"],
    }
    for cid in set(a["components"]) | set(b["components"]):
        ca, cb = a["components"].get(cid), b["components"].get(cid)
        out["components"][cid] = {
            "utilisation_avg": _delta(ca["utilisation_avg"] if ca else 0, cb["utilisation_avg"] if cb else 0),
            "queue_wait_p95_ms": _delta(ca["queue_wait_ms"]["p95"] if ca else 0, cb["queue_wait_ms"]["p95"] if cb else 0),
            "present": [bool(ca), bool(cb)],
        }
    if cost_a and cost_b:
        out["hourly_cost"] = _delta(cost_a["hourly_cost"], cost_b["hourly_cost"])
        ua, ub = cost_a["unit_economics"], cost_b["unit_economics"]
        out["cost_per_request"] = _delta(ua.get("cost_per_request") or 0, ub.get("cost_per_request") or 0)
    return out
