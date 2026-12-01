"""Traditional distributed-infrastructure component models."""
from __future__ import annotations

from typing import Any, Literal

import simpy
from pydantic import Field

from engine.components.base import (
    AutoscalingConfig, BaseConfig, ComponentModel, Gen,
)
from engine.core.context import Request, SimError
from engine.graph.models import Distribution, Edge, EdgeType
from engine.resources.pool import ResourcePool


def _ln(mean: float, cv: float = 0.5) -> Any:
    return Field(default_factory=lambda: Distribution.lognormal(mean, cv))


# ---------------------------------------------------------------------------
# Client (workload entry point)
# ---------------------------------------------------------------------------


class ClientConfig(BaseConfig):
    rps: float = Field(100, ge=0, description="Default open-loop rate if no explicit workload is configured")
    pattern: Literal["constant", "ramp", "spike", "periodic", "random", "flash_crowd", "step"] = "constant"
    peak_rps: float | None = None
    read_ratio: float = Field(0.8, ge=0, le=1)
    request_size_kb: float = 2
    response_size_kb: float = 8
    region: str | None = None
    ai_requests: bool = Field(False, description="Requests carry token counts (AI workloads)")


class ClientModel(ComponentModel):
    type = "client"
    label = "Client"
    category = "traditional"
    icon = "users"
    description = "Users or client applications generating traffic. Entry point for workloads."
    Config = ClientConfig
    incoming = set()

    def handle(self, req: Request, edge: Edge | None) -> Gen:
        e = self.pick(self.deps, req)
        if e is None:
            raise SimError("failed", self.id, "client has no downstream connection")
        return (yield from self.sim.call(e, req))


# ---------------------------------------------------------------------------
# Generic service (application servers, microservices, gateways, ...)
# ---------------------------------------------------------------------------


class ServiceConfig(BaseConfig):
    replicas: int = Field(1, ge=1, le=10_000)
    workers_per_replica: int = Field(16, ge=1, description="Concurrent requests one replica can process")
    service_time_ms: Distribution = _ln(10)
    write_service_time_ms: Distribution | None = None
    max_queue: int | None = Field(5000, ge=0)
    blocking_io: bool = Field(True, description="Hold a worker while waiting on downstream calls (thread-per-request)")
    routing: Literal["sequential", "one", "parallel", "none"] = "sequential"
    instance_type: str = "general-4vcpu"
    cpu_cores_per_replica: float = 4
    memory_gb_per_replica: float = 8
    autoscaling: AutoscalingConfig = Field(default_factory=AutoscalingConfig)


class ServiceModel(ComponentModel):
    type = "app_server"
    label = "Application Server"
    icon = "server"
    description = "Stateless application tier. Worker pool with queueing; calls cache, database and other dependencies."
    Config = ServiceConfig
    incoming = {"http", "rpc", "tool_call", "message_consume", "data_transfer", "storage_access"}

    def initialize(self) -> None:
        c = self.cfg
        self.replicas = c.replicas
        self.pool = ResourcePool(self.env, c.replicas * c.workers_per_replica, self.id, c.max_queue)
        if c.autoscaling.enabled:
            self.replicas = max(c.autoscaling.min_replicas, min(c.replicas, c.autoscaling.max_replicas))
            self.pool.set_capacity(self.replicas * c.workers_per_replica)
            self.env.process(self._autoscaler())
        self.replica_seconds = 0.0
        self._last_rep_t = 0.0

    def pools(self) -> list[ResourcePool]:
        return [self.pool]

    def _account_replicas(self) -> None:
        now = self.env.now
        self.replica_seconds += self.replicas * (now - self._last_rep_t)
        self._last_rep_t = now

    def gauges(self) -> dict[str, float]:
        self._account_replicas()
        return {"replicas": float(self.replicas), "workers_busy": self.pool.in_use}

    def summary(self) -> dict[str, Any]:
        self._account_replicas()
        return {"replica_seconds": self.replica_seconds, "final_replicas": self.replicas}

    def set_replicas(self, n: int) -> None:
        self._account_replicas()
        self.replicas = n
        self.pool.set_capacity(n * self.cfg.workers_per_replica)

    def _autoscaler(self) -> Gen:
        a = self.cfg.autoscaling
        last_b, _, last_c = self.pool.snapshot()
        last_scale_in = -1e9
        self._pending = 0
        while True:
            yield self.env.timeout(a.evaluation_interval_s)
            b, _, c = self.pool.snapshot()
            util = (b - last_b) / (c - last_c) if c > last_c else 0.0
            last_b, last_c = b, c
            pressure = util + (0.2 if self.pool.queue_length > 0 else 0.0)
            if pressure > a.target_utilisation and self.replicas + self._pending < a.max_replicas:
                desired = min(a.max_replicas,
                              max(self.replicas + 1, round(self.replicas * pressure / a.target_utilisation)))
                add = desired - self.replicas - self._pending
                if add > 0:
                    self._pending += add
                    self.sim.metrics.event(self.env.now, "component.scaling", self.id, direction="out",
                                           replicas=self.replicas, target=desired, utilisation=round(util, 3))
                    self.env.process(self._provision(add))
            elif (util < a.target_utilisation * 0.5 and self.replicas > a.min_replicas and self._pending == 0
                  and self.env.now - last_scale_in > a.scale_in_cooldown_s):
                last_scale_in = self.env.now
                self.set_replicas(self.replicas - 1)
                self.sim.metrics.event(self.env.now, "component.scaling", self.id, direction="in",
                                       replicas=self.replicas, utilisation=round(util, 3))

    def _provision(self, n: int) -> Gen:
        yield self.env.timeout(self.cfg.autoscaling.provisioning_delay_s)
        self._pending -= n
        self.set_replicas(min(self.cfg.autoscaling.max_replicas, self.replicas + n))

    def lose_capacity(self, fraction: float) -> None:
        self._saved_replicas = self.replicas
        self.set_replicas(max(0, round(self.replicas * (1 - fraction))))

    def restore_capacity(self) -> None:
        self.set_replicas(max(self.replicas, getattr(self, "_saved_replicas", self.replicas)))

    # -- request path ---------------------------------------------------
    def service_dist(self, req: Request) -> Any:
        if req.op == "write" and self.cfg.write_service_time_ms is not None:
            return self.cfg.write_service_time_ms
        return self.cfg.service_time_ms

    def handle(self, req: Request, edge: Edge | None) -> Gen:
        yield from self.acquire(self.pool, req)
        released = False
        try:
            yield from self.busy(req, self.sample_ms(self.service_dist(req)))
            if not self.cfg.blocking_io:
                self.pool.release()
                released = True
            result = yield from self.downstream(req)
        finally:
            if not released:
                self.pool.release()
        return result

    def downstream(self, req: Request) -> Gen:
        routing = self.cfg.routing
        if routing == "none" or not self.deps:
            return {}
        if routing == "one":
            e = self.pick(self.deps, req)
            return (yield from self.sim.call(e, req)) if e else {}
        if routing == "parallel":
            yield from self.call_all_parallel(req, self.deps)
            return {}
        return (yield from self.cache_aside(req))

    def cache_aside(self, req: Request) -> Gen:
        """Sequential dependency calls with cache-aside semantics for reads."""
        caches = [e for e in self.deps if e.type == EdgeType.cache_access]
        dbs = [e for e in self.deps if e.type == EdgeType.database_query]
        others = [e for e in self.deps if e not in caches and e not in dbs]
        hit = False
        if caches and req.op == "read":
            for ce in self.matching(caches, req):
                try:
                    r = yield from self.sim.call(ce, req)
                    hit = bool(r.get("hit"))
                except SimError:
                    self.stats.extra["cache_fallbacks"] += 1
                    hit = False
                if hit:
                    break
        if not hit:
            for de in self.matching(dbs, req):
                yield from self.sim.call(de, req)
        for e in self.matching(others, req):
            yield from self.sim.call(e, req)
        return {}


# ---------------------------------------------------------------------------
# Load balancer
# ---------------------------------------------------------------------------


class LoadBalancerConfig(BaseConfig):
    strategy: Literal["round_robin", "least_connections", "random", "weighted"] = "round_robin"
    max_connections: int = Field(50_000, ge=1)
    processing_ms: Distribution = Field(default_factory=lambda: Distribution.const(0.2))
    health_check_interval_s: float = Field(5, gt=0)
    retry_on_failure: bool = Field(True, description="Passive health check: retry another backend on failure")
    replicas: int = Field(2, ge=1, description="LB instances (1 = single point of failure)")
    instance_type: str = "lb-standard"


class LoadBalancerModel(ComponentModel):
    type = "load_balancer"
    label = "Load Balancer"
    icon = "split"
    description = "Distributes requests across backends with health checking."
    Config = LoadBalancerConfig
    incoming = {"http", "rpc"}

    def initialize(self) -> None:
        self.pool = ResourcePool(self.env, self.cfg.max_connections, self.id, max_queue=10_000)
        self.healthy = {e.id: True for e in self.deps}
        self._rr = 0
        self.env.process(self._health_checks())

    def pools(self) -> list[ResourcePool]:
        return [self.pool]

    def gauges(self) -> dict[str, float]:
        return {"healthy_backends": float(sum(self.healthy.values()))}

    def _health_checks(self) -> Gen:
        while True:
            yield self.env.timeout(self.cfg.health_check_interval_s)
            for e in self.deps:
                ok = self.sim.models[e.target].up and not self.sim.network.is_partitioned(e)
                if ok != self.healthy[e.id]:
                    self.sim.metrics.event(self.env.now, "lb.backend_" + ("up" if ok else "down"), self.id, backend=e.target)
                self.healthy[e.id] = ok

    def choose(self, req: Request, exclude: set[str]) -> Edge | None:
        cands = [e for e in self.matching(self.deps, req) if self.healthy.get(e.id, True) and e.id not in exclude]
        if not cands:
            return None
        s = self.cfg.strategy
        if s == "round_robin":
            self._rr += 1
            return cands[self._rr % len(cands)]
        if s == "least_connections":
            return min(cands, key=lambda e: (self.sim.models[e.target].inflight, self.rng.random()))
        if s == "random":
            return cands[int(self.rng.random() * len(cands))]
        return self.rng.choice_weighted(cands, [e.config.weight for e in cands])

    def handle(self, req: Request, edge: Edge | None) -> Gen:
        yield from self.acquire(self.pool, req)
        try:
            yield from self.busy(req, self.sample_ms(self.cfg.processing_ms))
            tried: set[str] = set()
            attempts = 2 if self.cfg.retry_on_failure else 1
            last: SimError | None = None
            for _ in range(attempts):
                e = self.choose(req, tried)
                if e is None:
                    break
                tried.add(e.id)
                try:
                    return (yield from self.sim.call(e, req))
                except SimError as err:
                    last = err
                    if err.kind in ("unavailable", "network"):
                        self.healthy[e.id] = False
                        continue
                    raise
            raise last or SimError("unavailable", self.id, "no healthy backends")
        finally:
            self.pool.release()


# ---------------------------------------------------------------------------
# Databases
# ---------------------------------------------------------------------------


class DatabaseConfig(BaseConfig):
    engine: str = "postgresql"
    max_connections: int = Field(100, ge=1, description="Concurrent query slots per instance")
    read_query_ms: Distribution = _ln(4, 0.6)
    write_query_ms: Distribution = _ln(10, 0.6)
    read_replicas: int = Field(0, ge=0, le=64)
    replica_lag_ms: float = Field(20, ge=0)
    contention_factor: float = Field(0.3, ge=0, description="Service-time inflation at full utilisation (locks, IO)")
    storage_gb: float = 100
    max_queue: int | None = 20_000
    instance_type: str = "db-8vcpu"


class DatabaseModel(ComponentModel):
    type = "postgres"
    label = "PostgreSQL"
    icon = "database"
    description = "Relational database with connection-limited query processing and optional read replicas."
    Config = DatabaseConfig
    incoming = {"database_query", "storage_access", "tool_call"}
    default_incoming_edge = "database_query"

    def initialize(self) -> None:
        c = self.cfg
        self.primary = ResourcePool(self.env, c.max_connections, self.id + ":primary", c.max_queue)
        self.replica_pool = ResourcePool(self.env, c.max_connections * c.read_replicas, self.id + ":replicas",
                                         c.max_queue) if c.read_replicas else None

    def pools(self) -> list[ResourcePool]:
        return [self.primary] + ([self.replica_pool] if self.replica_pool else [])

    def gauges(self) -> dict[str, float]:
        g = {"connections_in_use": self.primary.in_use + (self.replica_pool.in_use if self.replica_pool else 0)}
        g["primary_util"] = self.primary.in_use / max(1, self.primary.capacity)
        return g

    def handle(self, req: Request, edge: Edge | None) -> Gen:
        write = req.op == "write"
        pool = self.primary if (write or not self.replica_pool) else self.replica_pool
        dist = self.cfg.write_query_ms if write else self.cfg.read_query_ms
        yield from self.acquire(pool, req)
        try:
            util = pool.in_use / max(1.0, pool.capacity)
            t = self.sample_ms(dist) * (1 + self.cfg.contention_factor * util * util)
            yield from self.busy(req, t)
        finally:
            pool.release()
        self.stats.extra["writes" if write else "reads"] += 1
        return {}


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------


class CacheConfig(BaseConfig):
    max_concurrency: int = Field(20_000, ge=1)
    op_latency_ms: Distribution = _ln(0.25, 0.4)
    hit_ratio: float = Field(0.8, ge=0, le=1)
    warmup_s: float = Field(0, ge=0, description="Time for the hit ratio to reach steady state (cold cache)")
    memory_gb: float = 16
    replicas: int = Field(1, ge=1)
    instance_type: str = "cache-16gb"


class CacheModel(ComponentModel):
    type = "redis"
    label = "Redis"
    icon = "zap"
    description = "In-memory cache. Reads hit with the configured ratio; misses fall through to the database."
    Config = CacheConfig
    incoming = {"cache_access"}
    default_incoming_edge = "cache_access"

    def initialize(self) -> None:
        self.pool = ResourcePool(self.env, self.cfg.max_concurrency, self.id, 100_000)
        self._prev = (0, 0)

    def pools(self) -> list[ResourcePool]:
        return [self.pool]

    def gauges(self) -> dict[str, float]:
        h, m = self.stats.extra["hits"], self.stats.extra["misses"]
        dh, dm = h - self._prev[0], m - self._prev[1]
        self._prev = (h, m)
        return {"hit_ratio": dh / (dh + dm) if dh + dm else 0.0}

    def summary(self) -> dict[str, Any]:
        h, m = self.stats.extra["hits"], self.stats.extra["misses"]
        return {"hit_ratio": h / (h + m) if h + m else 0.0, "hits": h, "misses": m}

    def handle(self, req: Request, edge: Edge | None) -> Gen:
        yield from self.acquire(self.pool, req)
        try:
            yield from self.busy(req, self.sample_ms(self.cfg.op_latency_ms))
        finally:
            self.pool.release()
        if req.op != "read":
            return {"hit": False}
        ratio = self.cfg.hit_ratio
        if self.cfg.warmup_s > 0:
            ratio *= min(1.0, self.env.now / self.cfg.warmup_s)
        hit = self.rng.random() < ratio
        self.stats.extra["hits" if hit else "misses"] += 1
        return {"hit": hit}


# ---------------------------------------------------------------------------
# Message queues (Kafka / RabbitMQ)
# ---------------------------------------------------------------------------


class QueueConfig(BaseConfig):
    partitions: int = Field(12, ge=1)
    consumers: int = Field(4, ge=0, description="Consumers per consumer group (one group per outgoing consume edge)")
    publish_latency_ms: Distribution = _ln(3, 0.5)
    broker_concurrency: int = Field(10_000, ge=1)
    brokers: int = Field(3, ge=1)
    max_deliveries: int = Field(3, ge=1)
    redelivery_backoff_ms: float = 500
    retention_hours: float = 168
    instance_type: str = "broker-standard"


class QueueModel(ComponentModel):
    type = "kafka"
    label = "Kafka"
    icon = "list"
    description = "Durable log. Producers publish asynchronously; consumer groups process at their own rate (lag)."
    Config = QueueConfig
    incoming = {"message_publish"}
    default_incoming_edge = "message_publish"
    parallelism_limited_by_partitions = True

    def initialize(self) -> None:
        self.pool = ResourcePool(self.env, self.cfg.broker_concurrency, self.id, 100_000)
        self.groups: list[tuple[Edge, simpy.Store]] = []
        consume = [e for e in self.deps if e.type == EdgeType.message_consume] or self.deps
        n = self.effective_consumers()
        self.active_consumers = n
        for e in consume:
            store = simpy.Store(self.env)
            self.groups.append((e, store))
            for i in range(n):
                self.env.process(self._consumer(e, store, i))
        self._consumer_busy = 0.0
        self._consumer_busy_t = 0.0
        self._consuming = 0

    def effective_consumers(self) -> int:
        c = self.cfg.consumers
        return min(c, self.cfg.partitions) if self.parallelism_limited_by_partitions else c

    def pools(self) -> list[ResourcePool]:
        return [self.pool]

    def queue_length(self) -> int:
        return sum(len(s.items) for _, s in self.groups)

    def gauges(self) -> dict[str, float]:
        return {"consumer_lag": float(self.queue_length()), "active_consumers": float(self.active_consumers),
                "consuming": float(self._consuming)}

    def lose_capacity(self, fraction: float) -> None:
        self._saved_consumers = self.active_consumers
        self.active_consumers = max(0, round(self.active_consumers * (1 - fraction)))

    def restore_capacity(self) -> None:
        self.active_consumers = getattr(self, "_saved_consumers", self.effective_consumers())

    def handle(self, req: Request, edge: Edge | None) -> Gen:
        yield from self.acquire(self.pool, req)
        try:
            yield from self.busy(req, self.sample_ms(self.cfg.publish_latency_ms))
        finally:
            self.pool.release()
        for _, store in self.groups:
            msg = req.child(self.sim.next_id(), created_at=self.env.now)
            msg.attribution = {}
            msg.spans = []
            msg.sampled = False
            msg.attrs["deliveries"] = 0
            store.put(msg)
        self.stats.extra["published"] += 1
        return {"published": True}

    def _consumer(self, edge: Edge, store: simpy.Store, idx: int) -> Gen:
        while True:
            if not self.up or idx >= self.active_consumers:
                yield self.env.timeout(1.0)
                continue
            msg = yield store.get()
            self._consuming += 1
            try:
                yield from self.sim.call(edge, msg)
                self.stats.extra["consumed"] += 1
                self.sim.metrics.async_latency.add(self.env.now - msg.created_at)
            except SimError:
                msg.attrs["deliveries"] += 1
                if msg.attrs["deliveries"] < self.cfg.max_deliveries:
                    yield self.env.timeout(self.cfg.redelivery_backoff_ms / 1000)
                    store.put(msg)
                else:
                    self.stats.extra["dead_lettered"] += 1
            finally:
                self._consuming -= 1


class RabbitConfig(QueueConfig):
    partitions: int = Field(1, ge=1, description="Queues (consumers are not limited by queue count)")
    consumers: int = 8


class RabbitModel(QueueModel):
    type = "rabbitmq"
    label = "RabbitMQ"
    description = "Message broker with competing consumers."
    Config = RabbitConfig
    parallelism_limited_by_partitions = False


# ---------------------------------------------------------------------------
# CDN / edge cache
# ---------------------------------------------------------------------------


class CDNConfig(BaseConfig):
    hit_ratio: float = Field(0.9, ge=0, le=1)
    edge_latency_ms: Distribution = _ln(4, 0.4)
    max_concurrency: int = Field(1_000_000, ge=1)
    egress_gb_price: float | None = None


class CDNModel(ComponentModel):
    type = "cdn"
    label = "CDN"
    icon = "globe"
    description = "Edge cache. Hits are served at the edge, misses go to the origin."
    Config = CDNConfig
    incoming = {"http"}

    def initialize(self) -> None:
        self.pool = ResourcePool(self.env, self.cfg.max_concurrency, self.id)

    def pools(self) -> list[ResourcePool]:
        return [self.pool]

    def handle(self, req: Request, edge: Edge | None) -> Gen:
        yield from self.acquire(self.pool, req)
        try:
            yield from self.busy(req, self.sample_ms(self.cfg.edge_latency_ms))
        finally:
            self.pool.release()
        self.stats.extra["egress_kb"] += req.response_kb
        if req.op == "read" and self.rng.random() < self.cfg.hit_ratio:
            self.stats.extra["hits"] += 1
            return {"hit": True}
        self.stats.extra["misses"] += 1
        e = self.pick(self.deps, req)
        return (yield from self.sim.call(e, req)) if e else {}


# ---------------------------------------------------------------------------
# Object storage
# ---------------------------------------------------------------------------


class ObjectStorageConfig(BaseConfig):
    first_byte_ms: Distribution = _ln(25, 0.5)
    throughput_mb_s: float = Field(100, gt=0, description="Per-request transfer throughput")
    max_concurrency: int = Field(5500, ge=1)
    stored_tb: float = 1


class ObjectStorageModel(ComponentModel):
    type = "object_storage"
    label = "Object Storage"
    icon = "archive"
    description = "S3-compatible storage: first-byte latency plus size-dependent transfer time."
    Config = ObjectStorageConfig
    incoming = {"storage_access", "http", "data_transfer", "tool_call"}
    default_incoming_edge = "storage_access"

    def initialize(self) -> None:
        self.pool = ResourcePool(self.env, self.cfg.max_concurrency, self.id, 50_000)

    def pools(self) -> list[ResourcePool]:
        return [self.pool]

    def handle(self, req: Request, edge: Edge | None) -> Gen:
        yield from self.acquire(self.pool, req)
        try:
            size_mb = (req.response_kb if req.op == "read" else req.size_kb) / 1024
            yield from self.busy(req, self.sample_ms(self.cfg.first_byte_ms) + size_mb / self.cfg.throughput_mb_s)
        finally:
            self.pool.release()
        return {}


# ---------------------------------------------------------------------------
# Serverless
# ---------------------------------------------------------------------------


class ServerlessConfig(BaseConfig):
    max_concurrency: int = Field(1000, ge=1)
    execution_ms: Distribution = _ln(50, 0.5)
    cold_start_ms: Distribution = _ln(400, 0.5)
    keep_alive_s: float = Field(300, ge=0)
    memory_mb: int = Field(512, ge=128)
    max_queue: int | None = 0


class ServerlessModel(ComponentModel):
    type = "serverless_function"
    label = "Serverless Function"
    category = "compute"
    icon = "cloud"
    description = "Function-as-a-service with a concurrency limit and cold starts beyond the warm pool."
    Config = ServerlessConfig
    incoming = {"http", "rpc", "message_consume", "tool_call"}

    def initialize(self) -> None:
        self.pool = ResourcePool(self.env, self.cfg.max_concurrency, self.id, self.cfg.max_queue)
        self.warm: list[float] = []  # last-used times of warm instances
        self.gb_seconds = 0.0

    def pools(self) -> list[ResourcePool]:
        return [self.pool]

    def summary(self) -> dict[str, Any]:
        return {"gb_seconds": self.gb_seconds, "cold_starts": self.stats.extra["cold_starts"]}

    def handle(self, req: Request, edge: Edge | None) -> Gen:
        try:
            yield from self.acquire(self.pool, req)
        except SimError as e:
            if e.kind == "queue_full":
                raise SimError("rate_limited", self.id, "concurrency limit (throttled)")
            raise
        now = self.env.now
        self.warm = [t for t in self.warm if now - t <= self.cfg.keep_alive_s]
        t0 = now
        try:
            if self.warm:
                self.warm.pop()
            else:
                self.stats.extra["cold_starts"] += 1
                yield from self.busy(req, self.sample_ms(self.cfg.cold_start_ms))
            yield from self.busy(req, self.sample_ms(self.cfg.execution_ms))
            for e in self.matching(self.deps, req):
                yield from self.sim.call(e, req)
        finally:
            self.pool.release()
            self.warm.append(self.env.now)
            self.gb_seconds += (self.env.now - t0) * self.cfg.memory_mb / 1024
        return {}
