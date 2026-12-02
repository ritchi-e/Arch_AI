"""Component plugin interface.

Every component type is a ``ComponentModel`` subclass registered in
``engine.components.registry``. A plugin provides:

* metadata (label, category, description)
* a typed configuration schema (``Config``, a Pydantic model -> JSON schema for the UI)
* allowed incoming edge types
* the simulation behaviour (``handle``) expressed as SimPy generators
* gauges/pools for metrics, and failure hooks

New component types are added by registering a new plugin; the simulator core
never switches on component type.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar, Generator

from pydantic import BaseModel, ConfigDict, Field

from engine.core.context import Request, SimError, Span
from engine.graph.models import Component, Edge, EdgeType
from engine.resources.pool import QueueFull, ResourcePool

if TYPE_CHECKING:  # pragma: no cover
    from engine.core.simulator import Simulation

Gen = Generator[Any, Any, Any]

SYNC_EDGE_TYPES = {
    EdgeType.http, EdgeType.rpc, EdgeType.database_query, EdgeType.cache_access, EdgeType.inference,
    EdgeType.agent_handoff, EdgeType.tool_call, EdgeType.data_transfer, EdgeType.storage_access,
}


class BaseConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AutoscalingConfig(BaseModel):
    enabled: bool = False
    min_replicas: int = Field(1, ge=1)
    max_replicas: int = Field(10, ge=1)
    target_utilisation: float = Field(0.7, gt=0, le=1)
    evaluation_interval_s: float = Field(10, gt=0)
    provisioning_delay_s: float = Field(30, ge=0)
    scale_in_cooldown_s: float = Field(60, ge=0)


class FailureBehaviour(BaseModel):
    model_config = ConfigDict(extra="allow")
    failure_rate_per_hour: float = Field(0.0, ge=0, description="Random crash rate (Poisson, per hour of virtual time)")
    mttr_s: float = Field(60, ge=0, description="Mean time to recover after a random crash")
    error_rate: float = Field(0.0, ge=0, le=1, description="Intrinsic per-request failure probability")


class ComponentModel:
    type: ClassVar[str] = ""
    label: ClassVar[str] = ""
    category: ClassVar[str] = "traditional"
    description: ClassVar[str] = ""
    icon: ClassVar[str] = "box"
    Config: ClassVar[type[BaseModel]] = BaseConfig
    defaults: ClassVar[dict[str, Any]] = {}
    request_path: ClassVar[bool] = True
    incoming: ClassVar[set[str] | None] = None  # allowed incoming edge types (None = any request edge)
    default_incoming_edge: ClassVar[str] = "http"
    is_group: ClassVar[bool] = False
    is_source: ClassVar[bool] = False  # generates its own traffic (e.g. scheduled jobs), like a client
    group: ClassVar[str] = ""  # palette sub-group within the category
    base_type: ClassVar[str] = ""  # the core model a variant derives from (economics, analysis); "" = own type
    default_behaviour: ClassVar[dict[str, Any]] = {}  # failure defaults, e.g. spot preemption rates

    def __init__(self, node: Component, sim: "Simulation"):
        self.node = node
        self.id = node.id
        self.sim = sim
        self.env = sim.env
        self.cfg = self.parse_config(node.config)
        self.behaviour = FailureBehaviour(**{**self.default_behaviour, **(node.behaviour or {})})
        self.rng = sim.sampler.child(node.id)
        self.stats = sim.metrics.component(node.id)
        self.up = True
        self.slowdown = 1.0
        self.inflight = 0
        self.provenance = node.metadata.get("provenance", "simulated")
        self.deps: list[Edge] = [e for e in sim.arch.out_edges(node.id) if e.type != EdgeType.contains]

    # -- plugin metadata --------------------------------------------------
    @classmethod
    def kind(cls) -> str:
        """Core model type this plugin behaves as (its own type unless it is a registered variant)."""
        return cls.base_type or cls.type

    @classmethod
    def parse_config(cls, raw: dict[str, Any]) -> BaseModel:
        return cls.Config(**{**cls.defaults, **(raw or {})})

    @classmethod
    def validate_config(cls, raw: dict[str, Any]) -> list[str]:
        try:
            cls.parse_config(raw)
            return []
        except Exception as exc:  # pydantic.ValidationError
            errs = getattr(exc, "errors", None)
            if callable(errs):
                return [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in errs()]
            return [str(exc)]

    @classmethod
    def describe(cls) -> dict[str, Any]:
        schema = cls.Config.model_json_schema()
        return {
            "type": cls.type,
            "label": cls.label,
            "category": cls.category,
            "description": cls.description,
            "icon": cls.icon,
            "request_path": cls.request_path,
            "is_group": cls.is_group,
            "is_source": cls.is_source,
            "group": cls.group,
            "base_type": cls.kind(),
            "incoming": sorted(cls.incoming) if cls.incoming is not None else None,
            "default_incoming_edge": cls.default_incoming_edge,
            "defaults": cls.parse_config({}).model_dump(mode="json"),
            "config_schema": schema,
            "schema_version": "1.0",
        }

    # -- lifecycle --------------------------------------------------------
    def initialize(self) -> None:
        """Create resources and background processes."""

    def pools(self) -> list[ResourcePool]:
        return []

    def util_integrals(self) -> tuple[float, float]:
        busy = cap = 0.0
        for p in self.pools():
            b, _q, c = p.snapshot()
            busy += b
            cap += c
        return busy, cap

    def queue_length(self) -> int:
        return sum(p.queue_length for p in self.pools())

    def gauges(self) -> dict[str, float]:
        return {}

    def summary(self) -> dict[str, Any]:
        """Component-specific summary for results."""
        return {}

    # -- failures ---------------------------------------------------------
    def fail(self, kind: str = "crash", **kw: Any) -> None:
        if kind == "degrade":
            self.slowdown = kw.get("latency_multiplier", 5.0)
            return
        if kind == "capacity_loss":
            self.lose_capacity(kw.get("capacity_fraction", 0.5))
            return
        self.up = False
        exc = SimError("unavailable", self.id, "component crashed")
        for p in self.pools():
            p.fail_waiters(exc)

    def recover(self, kind: str = "crash") -> None:
        if kind == "degrade":
            self.slowdown = 1.0
        elif kind == "capacity_loss":
            self.restore_capacity()
        else:
            self.up = True

    def lose_capacity(self, fraction: float) -> None:
        self._saved_caps = [p.capacity for p in self.pools()]
        for p in self.pools():
            p.set_capacity(p.capacity * (1 - fraction))

    def restore_capacity(self) -> None:
        for p, c in zip(self.pools(), getattr(self, "_saved_caps", [])):
            p.set_capacity(c)

    # -- request handling -------------------------------------------------
    def invoke(self, req: Request, edge: Edge | None = None) -> Gen:
        st = self.stats
        st.arrivals += 1
        if not self.up:
            st.record_error("unavailable")
            st.extra["errors_originated"] += 1
            raise SimError("unavailable", self.id)
        if self.behaviour.error_rate and self.rng.random() < self.behaviour.error_rate:
            st.record_error("failed")
            st.extra["errors_originated"] += 1
            raise SimError("failed", self.id, "intrinsic error")
        t0 = self.env.now
        span = None
        if req.sampled:
            span = Span(self.id, t0)
            req.spans.append(span)
        self.inflight += 1
        try:
            result = yield from self.handle(req, edge)
        except SimError as e:
            st.record_error(e.kind)
            if e.component == self.id:  # raised here, not propagated from a dependency
                st.extra["errors_originated"] += 1
            if span:
                span.end, span.status, span.detail = self.env.now, "error", str(e)
            raise
        finally:
            self.inflight -= 1
        st.completed += 1
        st.latency.add(self.env.now - t0)
        if span:
            span.end = self.env.now
            a = req.attribution.get(self.id)
            span.queue_s = a[0] if a else 0.0
        return result if result is not None else {}

    def handle(self, req: Request, edge: Edge | None) -> Gen:  # pragma: no cover - abstract
        raise NotImplementedError
        yield

    # -- helpers for plugins ----------------------------------------------
    def acquire(self, pool: ResourcePool, req: Request, amount: float = 1.0) -> Gen:
        t = self.env.now
        try:
            ev = pool.acquire(amount)
        except QueueFull:
            self.stats.rejected += 1
            raise SimError("queue_full", self.id, "queue limit reached")
        try:
            yield ev
        except BaseException:
            pool.cancel(ev)
            raise
        wait = self.env.now - t
        if not self.up:
            pool.release(amount)
            raise SimError("unavailable", self.id)
        self.stats.queue_sum += wait
        self.stats.queue_waits.add(wait)
        req.attribute(self.id, queue_s=wait)

    def busy(self, req: Request, seconds: float) -> Gen:
        seconds *= self.slowdown
        if seconds > 0:
            yield self.env.timeout(seconds)
        self.stats.service_sum += seconds
        req.attribute(self.id, service_s=seconds)

    def sample_ms(self, dist: Any) -> float:
        return self.rng.sample(dist) / 1000.0

    def matching(self, edges: list[Edge], req: Request) -> list[Edge]:
        return [e for e in edges if condition_matches(e.config.condition, req)]

    def pick(self, edges: list[Edge], req: Request) -> Edge | None:
        cands = self.matching(edges, req)
        if not cands:
            return None
        if len(cands) == 1:
            return cands[0]
        return self.rng.choice_weighted(cands, [e.config.weight for e in cands])

    def call_all_sequential(self, req: Request, edges: list[Edge]) -> Gen:
        results = []
        for e in self.matching(edges, req):
            results.append((yield from self.sim.call(e, req)))
        return results

    def call_all_parallel(self, req: Request, edges: list[Edge]) -> Gen:
        gens = [self.sim.call(e, req) for e in self.matching(edges, req)]
        return (yield from self.sim.parallel(gens))


def condition_matches(cond: str | None, req: Request) -> bool:
    if not cond:
        return True
    c = cond.strip().lower()
    if c in ("read", "write", "ai"):
        return req.op == c
    for op in (">=", "<=", ">", "<", "=="):
        if op in c:
            field, val = (x.strip() for x in c.split(op, 1))
            try:
                v = float(val)
            except ValueError:
                return True
            cur = getattr(req, field, None)
            if cur is None:
                cur = req.attrs.get(field)
            if cur is None:
                return False
            cur = float(cur)
            return {">=": cur >= v, "<=": cur <= v, ">": cur > v, "<": cur < v, "==": cur == v}[op]
    if c.startswith("workload="):
        return req.workload_id == c.split("=", 1)[1]
    return True


class InfrastructureModel(ComponentModel):
    """Non request-path component (racks, power, cooling, groups). Used by economics."""

    request_path = False
    incoming = {"contains"}
    default_incoming_edge = "contains"

    def handle(self, req: Request, edge: Edge | None) -> Gen:
        raise SimError("failed", self.id, f"{self.label} is not on the request path")
        yield
