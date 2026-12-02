"""Discrete-event simulation engine (SimPy, virtual time).

``Simulation`` is independent of the UI, API, assistant and adapters: it takes a
canonical ``Architecture`` plus a ``SimulationConfig`` and returns a JSON-able
result. It can be driven from a script, the CLI, an API worker or tests.
"""
from __future__ import annotations

import hashlib
import json
import time
from typing import Any, Callable, Generator

import simpy

from engine import ENGINE_VERSION
from engine.catalog import Catalog, default_catalog
from engine.components import registry
from engine.components.base import ComponentModel
from engine.core.context import Request, SimError
from engine.failures.injector import FailureInjector
from engine.failures.recovery import CircuitBreaker
from engine.graph.models import Architecture, Edge, SimulationConfig, TrafficPattern, WorkloadSource
from engine.graph.traversal import resolve_regions
from engine.graph.validator import validate_architecture
from engine.metrics.collector import MetricsCollector
from engine.metrics.percentiles import summarize
from engine.resources.network import NetworkModel
from engine.workloads.distributions import Sampler
from engine.workloads.generator import WorkloadGenerator

ProgressCallback = Callable[[dict[str, Any]], None]


class SimulationInvalid(Exception):
    def __init__(self, report):
        self.report = report
        super().__init__("; ".join(i.message for i in report.errors))


class SimulationCancelled(Exception):
    pass


class _Failure:
    __slots__ = ("exc",)

    def __init__(self, exc: SimError):
        self.exc = exc


def architecture_hash(arch: Architecture) -> str:
    data = arch.model_dump(mode="json", exclude={"id"})
    for n in data["nodes"]:
        n.pop("position", None)
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:16]


def default_workloads(arch: Architecture) -> list[WorkloadSource]:
    out = []
    for n in arch.nodes:
        if n.type != "client":
            continue
        c = registry.get("client").parse_config(n.config)
        out.append(WorkloadSource(
            id=f"wl-{n.id}", name=f"{n.name or n.id} default", entry_node=n.id, read_ratio=c.read_ratio,
            pattern=TrafficPattern(type=c.pattern, rps=c.rps, peak_rps=c.peak_rps),
            request_size_kb={"type": "constant", "mean": c.request_size_kb},
            response_size_kb={"type": "constant", "mean": c.response_size_kb},
        ))
    return out


class Simulation:
    def __init__(self, arch: Architecture, config: SimulationConfig | None = None, catalog: Catalog | None = None,
                 progress: ProgressCallback | None = None):
        self.arch = arch
        self.config = config or SimulationConfig()
        self.catalog = catalog or default_catalog()
        self.progress = progress
        report = validate_architecture(arch, self.catalog, for_simulation=True)
        if not report.valid:
            raise SimulationInvalid(report)
        self.validation = report
        self.env = simpy.Environment()
        self.sampler = Sampler(self.config.seed)
        self.metrics = MetricsCollector(self.config.metrics_window_s, self.config.warmup_s, self.config.seed)
        self.arch_types = {n.id: n.type for n in arch.nodes}
        self.region_of = resolve_regions(arch)
        self.network = NetworkModel(self)
        self.breakers: dict[str, CircuitBreaker] = {
            e.id: CircuitBreaker(e.config.circuit_breaker) for e in arch.edges
            if e.config.circuit_breaker and e.config.circuit_breaker.enabled}
        self._id = 0
        self.models: dict[str, ComponentModel] = {}
        for n in arch.nodes:
            cls = registry.get(n.type)
            if not cls.request_path:
                continue
            self.models[n.id] = cls(n, self)
        for m in self.models.values():
            m.initialize()
        self.workloads = self.config.workloads or default_workloads(arch)
        self.injector = FailureInjector(self, list(self.config.failures), self.config.random_failures)
        self._overloaded: set[str] = set()
        self._wall_start = 0.0

    # -- ids ---------------------------------------------------------------
    def next_id(self) -> int:
        self._id += 1
        return self._id

    # -- request execution primitives -------------------------------------
    def call(self, edge: Edge, req: Request) -> Generator[Any, Any, Any]:
        """Traverse an edge and invoke its target with timeout/retry/circuit-breaker semantics."""
        target = self.models[edge.target]
        ec = edge.config
        cb = self.breakers.get(edge.id)
        attempts = ec.retries + 1
        for attempt in range(attempts):
            if cb and not cb.allow(self.env.now):
                self.metrics.edge(edge.id)["short_circuited"] += 1
                raise SimError("circuit_open", edge.target, f"circuit open on {edge.id}")
            try:
                if ec.timeout_ms:
                    result = yield from self.with_timeout(self._attempt(edge, target, req), ec.timeout_ms / 1000,
                                                          edge.target)
                else:
                    result = yield from self._attempt(edge, target, req)
                if cb:
                    self._breaker_record(cb, edge, True)
                return result
            except SimError as e:
                if cb:
                    self._breaker_record(cb, edge, False)
                if attempt + 1 < attempts and e.retryable:
                    self.metrics.edge(edge.id)["retries"] += 1
                    self.metrics.component(edge.target).retries += 1
                    req.retries += 1
                    backoff = ec.retry_backoff_ms / 1000 * (2 ** attempt) * (0.5 + self.sampler.random())
                    t = self.env.now
                    yield self.env.timeout(backoff)
                    req.attribute(f"retry:{edge.target}", service_s=self.env.now - t)
                    continue
                raise

    def _breaker_record(self, cb: CircuitBreaker, edge: Edge, ok: bool) -> None:
        tr = cb.record(self.env.now, ok)
        if tr:
            self.metrics.event(self.env.now, f"circuit.{tr}", edge.target, edge=edge.id)

    def _attempt(self, edge: Edge, target: ComponentModel, req: Request):
        yield from self.network.traverse(edge, req.size_kb, req)
        result = yield from target.invoke(req, edge)
        yield from self.network.traverse(edge, req.response_kb, req, reverse=True)
        return result

    def _safe(self, gen):
        try:
            return (yield from gen)
        except SimError as e:
            return _Failure(e)

    def with_timeout(self, gen, seconds: float, component: str):
        proc = self.env.process(self._safe(gen))
        to = self.env.timeout(seconds)
        res = yield proc | to
        if proc in res:
            out = res[proc]
            if isinstance(out, _Failure):
                raise out.exc
            return out
        self.metrics.component(component).record_error("timeout")
        raise SimError("timeout", component, f"exceeded {seconds * 1000:.0f} ms")

    def parallel(self, gens: list, raise_first: bool = True):
        """Run sub-operations concurrently; latency is the critical path (slowest branch)."""
        if not gens:
            return []
        procs = [self.env.process(self._safe(g)) for g in gens]
        yield self.env.all_of(procs)
        outs = [p.value for p in procs]
        if raise_first:
            for o in outs:
                if isinstance(o, _Failure):
                    raise o.exc
            return outs
        return [o.exc if isinstance(o, _Failure) else o for o in outs]

    def run_request(self, req: Request, entry: str):
        m = self.metrics
        m.request_started(self.env.now)
        if m.inflight > self.config.max_inflight:
            m.request_finished(self.env.now, req.created_at, False, req.workload_id, "client_overload", entry)
            return
        ok, kind, comp = True, None, None
        try:
            yield from self.models[entry].invoke(req)
        except SimError as e:
            ok, kind, comp = False, e.kind, e.component
        m.request_finished(self.env.now, req.created_at, ok, req.workload_id, kind, comp)
        if req.created_at >= self.config.warmup_s:
            for cid, (q, s) in req.attribution.items():
                a = self._attrib.setdefault(cid, [0.0, 0.0, 0])
                a[0] += q
                a[1] += s
                a[2] += 1
            self._attrib_requests += 1
            if req.sampled and len(m.traces) < self.config.max_traces:
                m.traces.append({
                    "correlation_id": req.correlation_id, "workload": req.workload_id, "op": req.op,
                    "start_ms": round(req.created_at * 1000, 3),
                    "latency_ms": round((self.env.now - req.created_at) * 1000, 3),
                    "status": "ok" if ok else f"error:{kind}@{comp}", "retries": req.retries,
                    "spans": [s.to_dict() for s in req.spans[:200]],
                })

    # -- sampling ----------------------------------------------------------
    def _sampler(self):
        w = self.config.metrics_window_s
        while True:
            yield self.env.timeout(w)
            snap = self.metrics.sample(self.env.now, self.models)
            for cid, row in snap.items():
                hot = row["util"] >= 0.95 or (row["queue"] > 50 and row["util"] >= 0.8)
                if hot and cid not in self._overloaded:
                    self._overloaded.add(cid)
                    self.metrics.event(self.env.now, "component.overloaded", cid, utilisation=round(row["util"], 3),
                                       queue=row["queue"])
                elif not hot and cid in self._overloaded and row["util"] < 0.8:
                    self._overloaded.discard(cid)
                    self.metrics.event(self.env.now, "component.recovered_from_overload", cid)
            if self.progress:
                g = self.metrics.series["global"]
                self.progress({
                    "t": self.env.now, "duration": self.config.duration_s,
                    "progress": min(1.0, self.env.now / self.config.duration_s),
                    "global": {k: v[-1] for k, v in g.items()},
                    "components": {cid: {k: round(v, 4) for k, v in row.items()} for cid, row in snap.items()},
                    "events": [e for e in self.metrics.events if e["t"] > self.env.now - w],
                    "wall_s": time.perf_counter() - self._wall_start,
                })

    # -- run -----------------------------------------------------------------
    def run(self) -> dict[str, Any]:
        self._wall_start = time.perf_counter()
        self._attrib: dict[str, list] = {}
        self._attrib_requests = 0
        for wl in self.workloads:
            entries = [wl.entry_node] if wl.entry_node else [n.id for n in self.arch.nodes if n.type == "client"]
            if entries:  # architectures driven only by scheduled jobs have no client entry points
                WorkloadGenerator(self, wl, entries).start()
        self.injector.start()
        self.env.process(self._sampler())
        self.env.run(until=self.config.duration_s)
        return self.results(time.perf_counter() - self._wall_start)

    # -- results -------------------------------------------------------------
    def results(self, wall_s: float) -> dict[str, Any]:
        from engine.analysis.bottlenecks import detect_bottlenecks

        m = self.metrics
        cfg = self.config
        measured_s = max(1e-9, cfg.duration_s - cfg.warmup_s)
        total = m.requests_completed + m.requests_failed
        lat = m.latency_summary()
        comps: dict[str, Any] = {}
        n_req = max(1, self._attrib_requests)
        for cid, model in self.models.items():
            st = m.component(cid)
            a = self._attrib.get(cid, [0.0, 0.0, 0])
            comps[cid] = {
                "id": cid, "type": model.node.type, "name": model.node.name or cid, "provenance": model.provenance,
                "arrivals": st.arrivals, "completed": st.completed, "errors": st.errors,
                "error_kinds": dict(st.error_kinds), "rejected": st.rejected, "retries": st.retries,
                "throughput_rps": st.completed / cfg.duration_s,
                "utilisation_avg": m.window_mean(cid, "util", cfg.warmup_s),
                "utilisation_peak": m.window_max(cid, "util", cfg.warmup_s),
                "queue_avg": m.window_mean(cid, "queue", cfg.warmup_s),
                "queue_peak": m.window_max(cid, "queue", 0),
                "queue_wait_ms": summarize(st.queue_waits.values, 1000),
                "latency_ms": summarize(st.latency.values, 1000),
                "latency_contribution_ms": {"queue": a[0] / n_req * 1000, "service": a[1] / n_req * 1000},
                "counters": dict(st.extra),
                "details": model.summary(),
            }
        edges = {eid: dict(c) for eid, c in m.edge_stats.items()}
        net_contrib = sum(v[1] for k, v in self._attrib.items() if k.startswith("net:")) / n_req * 1000
        retry_contrib = sum(v[1] for k, v in self._attrib.items() if k.startswith("retry:")) / n_req * 1000
        summary = {
            "requests": total,
            "completed": m.requests_completed,
            "failed": m.requests_failed,
            "error_rate": m.requests_failed / total if total else 0.0,
            "throughput_rps": m.requests_completed / measured_s,
            "offered_rps": m.requests_offered / measured_s,
            "unfinished": m.requests_offered - total,
            "latency_ms": lat,
            "latency_by_workload": {k: summarize(r.values, 1000) for k, r in m.request_latency_by_workload.items()},
            "failure_kinds": dict(m.failure_kinds),
            "failure_components": dict(m.failure_components),
            "async_latency_ms": summarize(m.async_latency.values, 1000),
            "network_ms_per_request": net_contrib,
            "retry_ms_per_request": retry_contrib,
            "counters": dict(m.counters),
            "inflight_at_end": m.inflight,
            "wall_clock_s": wall_s,
            "speedup": cfg.duration_s / wall_s if wall_s > 0 else None,
        }
        result = {
            "run": {
                "engine_version": ENGINE_VERSION,
                "seed": cfg.seed,
                "duration_s": cfg.duration_s,
                "warmup_s": cfg.warmup_s,
                "metrics_window_s": cfg.metrics_window_s,
                "architecture_hash": architecture_hash(self.arch),
                "catalog_versions": self.catalog.versions(),
                "config": cfg.model_dump(mode="json"),
                "workloads": [w.model_dump(mode="json") for w in self.workloads],
                "component_versions": {n.id: n.schema_version for n in self.arch.nodes},
                "basis": "simulated (discrete-event model); components marked measured-derived use distributions "
                         "fitted from real executions",
            },
            "summary": summary,
            "components": comps,
            "edges": edges,
            "timeseries": m.series,
            "events": m.events,
            "failures": self.injector.log,
            "traces": m.traces,
            "validation": self.validation.to_dict(),
        }
        result["bottlenecks"] = detect_bottlenecks(result, self.arch)
        return result


def simulate(arch: Architecture | dict, config: SimulationConfig | dict | None = None, **kw: Any) -> dict[str, Any]:
    """Convenience entry point usable from scripts.

    ``arch`` may be an exported architecture file whose embedded ``simulation`` block is
    used as the base config; keys in ``config`` override it.
    """
    if isinstance(arch, Architecture):
        a, embedded = arch, {}
    else:
        data = dict(arch)
        embedded = data.pop("simulation", None) or {}
        a = Architecture(**data)
    if isinstance(config, SimulationConfig):
        c = config
    elif config is None and not embedded:
        c = None
    else:
        c = SimulationConfig(**{**embedded, **(config or {})})
    return Simulation(a, c, **kw).run()
