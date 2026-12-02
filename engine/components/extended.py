"""Component models with behaviour that the core service/database/queue models do not cover.

* ``RateLimiterModel``     token-bucket admission control in front of a dependency
* ``SemanticCacheModel``   LLM response cache keyed on prompt similarity
* ``ExternalAPIModel``     third-party SaaS dependency with provider rate limits and per-call pricing
* ``ScheduledJobModel``    self-triggering batch work (cron, ETL, batch inference, document ingestion)
* ``HumanReviewModel``     human-in-the-loop review of a sampled share of requests
* ``MediaModelModel``      inference whose cost scales with payload units (audio seconds, images, frames)

All are ordinary plugins: they are registered in ``engine.components.registry`` and the
simulator core does not know about them.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from engine.components.base import BaseConfig, ComponentModel, Gen
from engine.core.context import Request, SimError
from engine.graph.models import Distribution, Edge
from engine.resources.pool import ResourcePool
from engine.metrics.percentiles import Reservoir, summarize


def _ln(mean: float, cv: float = 0.5) -> Any:
    return Field(default_factory=lambda: Distribution.lognormal(mean, cv))


def _const(v: float) -> Any:
    return Field(default_factory=lambda: Distribution.const(v))


def _forward(model: ComponentModel, req: Request, routing: str) -> Gen:
    """Call dependencies: ``one`` (weighted pick), ``sequential`` or ``parallel``."""
    if not model.deps or routing == "none":
        return {}
    if routing == "one":
        e = model.pick(model.deps, req)
        return (yield from model.sim.call(e, req)) if e else {}
    if routing == "parallel":
        yield from model.call_all_parallel(req, model.deps)
        return {}
    results = yield from model.call_all_sequential(req, model.deps)
    return results[-1] if results else {}


# ---------------------------------------------------------------------------
# Rate limiter
# ---------------------------------------------------------------------------


class RateLimiterConfig(BaseConfig):
    rate_per_s: float = Field(1000, gt=0, description="Sustained admitted requests per second (token refill rate)")
    burst: int = Field(200, ge=1, description="Bucket size: requests admitted in a burst above the rate")
    check_latency_ms: Distribution = _ln(0.3, 0.3)
    routing: Literal["one", "sequential", "parallel"] = "one"
    instance_type: str = "general-2vcpu"
    replicas: int = Field(2, ge=1)


class RateLimiterModel(ComponentModel):
    type = "rate_limiter"
    label = "Rate Limiter"
    category = "traditional"
    icon = "gauge"
    description = ("Token-bucket admission control. Requests above the configured rate and burst are rejected "
                   "with rate_limited (retryable by callers), protecting the dependencies behind it.")
    Config = RateLimiterConfig
    incoming = {"http", "rpc", "tool_call", "inference"}

    def initialize(self) -> None:
        self.tokens = float(self.cfg.burst)
        self.last = 0.0

    def _take(self) -> bool:
        now = self.env.now
        self.tokens = min(self.cfg.burst, self.tokens + (now - self.last) * self.cfg.rate_per_s)
        self.last = now
        if self.tokens >= 1:
            self.tokens -= 1
            return True
        return False

    def gauges(self) -> dict[str, float]:
        return {"bucket_tokens": self.tokens}

    def handle(self, req: Request, edge: Edge | None) -> Gen:
        yield from self.busy(req, self.sample_ms(self.cfg.check_latency_ms))
        if not self._take():
            self.stats.extra["rejected_rate_limited"] += 1
            raise SimError("rate_limited", self.id, f"over {self.cfg.rate_per_s:g} req/s")
        self.stats.extra["admitted"] += 1
        return (yield from _forward(self, req, self.cfg.routing))


# ---------------------------------------------------------------------------
# Semantic cache
# ---------------------------------------------------------------------------


class SemanticCacheConfig(BaseConfig):
    hit_ratio: float = Field(0.3, ge=0, le=1, description="Share of prompts answered from cache (similarity hit)")
    lookup_ms: Distribution = _ln(12, 0.4)
    warmup_s: float = Field(60, ge=0, description="Time for the hit ratio to reach steady state")
    max_concurrency: int = Field(2000, ge=1)
    replicas: int = Field(1, ge=1)
    instance_type: str = "cache-16gb"


class SemanticCacheModel(ComponentModel):
    type = "semantic_cache"
    label = "Semantic Cache"
    category = "ai"
    icon = "zap"
    description = ("Caches LLM responses keyed on prompt-embedding similarity. Hits return without calling the "
                   "model, saving tokens and GPU time; misses forward to the model behind it.")
    Config = SemanticCacheConfig
    incoming = {"inference", "http", "rpc", "tool_call"}
    default_incoming_edge = "inference"

    def initialize(self) -> None:
        self.pool = ResourcePool(self.env, self.cfg.max_concurrency * self.cfg.replicas, self.id, None)

    def pools(self) -> list[ResourcePool]:
        return [self.pool]

    def gauges(self) -> dict[str, float]:
        h, m = self.stats.extra["hits"], self.stats.extra["misses"]
        return {"hit_ratio": h / (h + m) if h + m else 0.0}

    def handle(self, req: Request, edge: Edge | None) -> Gen:
        yield from self.acquire(self.pool, req)
        try:
            yield from self.busy(req, self.sample_ms(self.cfg.lookup_ms))
        finally:
            self.pool.release()
        ratio = self.cfg.hit_ratio
        if self.cfg.warmup_s:
            ratio *= min(1.0, self.env.now / self.cfg.warmup_s)
        if self.rng.random() < ratio:
            self.stats.extra["hits"] += 1
            self.stats.extra["tokens_saved"] += req.input_tokens + req.output_tokens
            return {"hit": True, "cached": True}
        self.stats.extra["misses"] += 1
        return (yield from _forward(self, req, "one"))


# ---------------------------------------------------------------------------
# External (third-party) API
# ---------------------------------------------------------------------------


class ExternalAPIConfig(BaseConfig):
    provider: str = "third-party"
    latency_ms: Distribution = _ln(120, 0.6)
    concurrency_limit: int = Field(100, ge=1, description="Concurrent calls the provider allows this account")
    rate_limit_per_s: float | None = Field(50, gt=0, description="Provider rate limit; excess calls get 429")
    price_per_1k_calls: float = Field(0.0, ge=0, description="Usage cost charged by the provider")
    max_queue: int | None = Field(1000, ge=0)


class ExternalAPIModel(ComponentModel):
    type = "external_api"
    label = "External API"
    category = "traditional"
    icon = "plug"
    description = ("Third-party SaaS dependency outside your control: provider latency, concurrency and rate "
                   "limits (429), intrinsic error rate and per-call pricing.")
    Config = ExternalAPIConfig
    incoming = {"http", "rpc", "tool_call", "inference", "message_consume"}

    def initialize(self) -> None:
        self.pool = ResourcePool(self.env, self.cfg.concurrency_limit, self.id, self.cfg.max_queue)
        self.tokens = float(self.cfg.rate_limit_per_s or 0)
        self.last = 0.0

    def pools(self) -> list[ResourcePool]:
        return [self.pool]

    def handle(self, req: Request, edge: Edge | None) -> Gen:
        rl = self.cfg.rate_limit_per_s
        if rl:
            now = self.env.now
            self.tokens = min(rl, self.tokens + (now - self.last) * rl)
            self.last = now
            if self.tokens < 1:
                self.stats.extra["throttled_429"] += 1
                raise SimError("rate_limited", self.id, "provider rate limit (429)")
            self.tokens -= 1
        yield from self.acquire(self.pool, req)
        try:
            yield from self.busy(req, self.sample_ms(self.cfg.latency_ms))
        finally:
            self.pool.release()
        self.stats.extra["billable_calls"] += 1
        return {}

    def summary(self) -> dict[str, Any]:
        return {"billable_calls": self.stats.extra["billable_calls"], "price_per_1k_calls": self.cfg.price_per_1k_calls}


# ---------------------------------------------------------------------------
# Scheduled / batch jobs
# ---------------------------------------------------------------------------


class ScheduledJobConfig(BaseConfig):
    interval_s: float = Field(60, gt=0, description="Time between job runs")
    start_offset_s: float = Field(5, ge=0)
    items_per_run: Distribution = _const(500)
    parallelism: int = Field(16, ge=1, description="Items processed concurrently within a run")
    routing: Literal["sequential", "one", "parallel"] = Field(
        "sequential", description="How each item calls the dependencies (sequential = pipeline stages in edge order)")
    operation: Literal["read", "write", "ai"] = "write"
    item_size_kb: Distribution = _const(4)
    input_tokens: Distribution = _ln(800, 0.5)
    output_tokens: Distribution = _ln(150, 0.5)
    per_item_overhead_ms: Distribution = _ln(2, 0.5)
    instance_type: str = "general-4vcpu"
    replicas: int = Field(1, ge=1)


class ScheduledJobModel(ComponentModel):
    type = "scheduled_job"
    label = "Scheduled Job"
    category = "compute"
    icon = "clock"
    description = ("Self-triggering batch work (cron). Every interval it processes a batch of items against its "
                   "dependencies with bounded parallelism; reports run duration and overruns.")
    Config = ScheduledJobConfig
    incoming: set[str] = set()
    is_source = True

    def initialize(self) -> None:
        self.slots = ResourcePool(self.env, self.cfg.parallelism, self.id, None)
        self.run_durations = Reservoir(5000, 11)
        self.backlog = 0
        self.runs = self.overruns = 0
        self.env.process(self._scheduler())

    def pools(self) -> list[ResourcePool]:
        return [self.slots]

    def gauges(self) -> dict[str, float]:
        return {"job_backlog": float(self.backlog), "job_runs": float(self.runs)}

    def summary(self) -> dict[str, Any]:
        return {"runs": self.runs, "overruns": self.overruns, "run_duration_s": summarize(self.run_durations.values)}

    def handle(self, req: Request, edge: Edge | None) -> Gen:
        raise SimError("failed", self.id, "scheduled jobs are triggered by their schedule, not by callers")
        yield

    def _scheduler(self) -> Gen:
        yield self.env.timeout(self.cfg.start_offset_s)
        running = None
        while True:
            if running is not None and running.is_alive:
                self.overruns += 1
                self.sim.metrics.event(self.env.now, "job.overrun", self.id, backlog=self.backlog)
            running = self.env.process(self._run())
            yield self.env.timeout(self.cfg.interval_s)

    def _run(self) -> Gen:
        if not self.up:
            return
        n = max(0, int(self.rng.sample(self.cfg.items_per_run)))
        self.backlog += n
        t0 = self.env.now
        procs = [self.env.process(self._item()) for _ in range(n)]
        if procs:
            yield self.env.all_of(procs)
        self.runs += 1
        self.run_durations.add(self.env.now - t0)

    def _item(self) -> Gen:
        c = self.cfg
        req = Request(id=self.sim.next_id(), correlation_id="", workload_id=f"job:{self.id}",
                      created_at=self.env.now, op=c.operation, size_kb=self.rng.sample(c.item_size_kb),
                      input_tokens=max(1, int(self.rng.sample(c.input_tokens))),
                      output_tokens=max(1, int(self.rng.sample(c.output_tokens))))
        req.correlation_id = f"{self.id}-{req.id}"
        st = self.stats
        st.arrivals += 1
        t0 = self.env.now
        yield self.slots.acquire()
        try:
            if not self.up:
                st.record_error("unavailable")
                return
            yield from self.busy(req, self.sample_ms(c.per_item_overhead_ms))
            yield from _forward(self, req, c.routing)
            st.completed += 1
            st.latency.add(self.env.now - t0)
        except SimError as e:
            st.record_error(e.kind)
        finally:
            self.slots.release()
            self.backlog -= 1


# ---------------------------------------------------------------------------
# Human-in-the-loop review
# ---------------------------------------------------------------------------


class HumanReviewConfig(BaseConfig):
    review_fraction: float = Field(0.05, ge=0, le=1, description="Share of requests routed to a human reviewer")
    reviewers: int = Field(10, ge=1, description="Reviewers on shift (concurrent reviews)")
    review_time_s: Distribution = _ln(90, 0.6)
    rejection_rate: float = Field(0.1, ge=0, le=1, description="Share of reviewed items the reviewer rejects")
    max_queue: int | None = Field(None, ge=0)
    cost_per_review: float = Field(0.5, ge=0)


class HumanReviewModel(ComponentModel):
    type = "human_review"
    label = "Human Review"
    category = "ai"
    icon = "user-check"
    description = ("Human-in-the-loop approval: a sampled share of requests waits for one of N reviewers "
                   "(minutes, not milliseconds); rejected items fail. Others pass straight through.")
    Config = HumanReviewConfig
    incoming = {"http", "rpc", "tool_call", "agent_handoff", "message_consume"}

    def initialize(self) -> None:
        self.pool = ResourcePool(self.env, self.cfg.reviewers, self.id, self.cfg.max_queue)

    def pools(self) -> list[ResourcePool]:
        return [self.pool]

    def summary(self) -> dict[str, Any]:
        return {"reviews": self.stats.extra["reviews"], "cost_per_review": self.cfg.cost_per_review}

    def handle(self, req: Request, edge: Edge | None) -> Gen:
        if self.rng.random() < self.cfg.review_fraction:
            yield from self.acquire(self.pool, req)
            try:
                yield from self.busy(req, self.rng.sample(self.cfg.review_time_s))
            finally:
                self.pool.release()
            self.stats.extra["reviews"] += 1
            if self.rng.random() < self.cfg.rejection_rate:
                self.stats.extra["rejected"] += 1
                raise SimError("failed", self.id, "rejected by reviewer")
        return (yield from _forward(self, req, "one"))


# ---------------------------------------------------------------------------
# Payload-scaled media / ML inference
# ---------------------------------------------------------------------------


class MediaModelConfig(BaseConfig):
    model: str = "whisper-large-v3"
    units: Distribution = _ln(30, 0.6)
    unit_name: str = Field("audio_seconds", description="What one unit is: audio seconds, images, frames, rows...")
    base_ms: Distribution = _ln(40, 0.3)
    ms_per_unit: float = Field(8.0, ge=0, description="Processing time per unit on one replica slot")
    replicas: int = Field(1, ge=1)
    concurrency_per_replica: int = Field(4, ge=1)
    gpu_model: str | None = "L4"
    gpus_per_replica: int = Field(1, ge=0, description="0 = CPU-only serving")
    instance_type: str = "compute-16vcpu"
    max_queue: int | None = Field(2000, ge=0)
    model_load_s: float = Field(0, ge=0)


class MediaModelModel(ComponentModel):
    type = "media_model"
    label = "Media Model"
    category = "ai"
    icon = "sparkles"
    description = "Inference whose cost scales with payload units (audio seconds, images, video frames, rows)."
    Config = MediaModelConfig
    incoming = {"inference", "http", "rpc", "tool_call", "message_consume"}
    default_incoming_edge = "inference"

    def initialize(self) -> None:
        c = self.cfg
        self.pool = ResourcePool(self.env, c.replicas * c.concurrency_per_replica, self.id, c.max_queue)
        self.ready_at = c.model_load_s

    def pools(self) -> list[ResourcePool]:
        return [self.pool]

    def handle(self, req: Request, edge: Edge | None) -> Gen:
        if self.env.now < self.ready_at:
            raise SimError("unavailable", self.id, "model loading")
        units = max(0.0, self.rng.sample(self.cfg.units))
        yield from self.acquire(self.pool, req)
        try:
            yield from self.busy(req, self.sample_ms(self.cfg.base_ms) + units * self.cfg.ms_per_unit / 1000)
        finally:
            self.pool.release()
        self.stats.extra["units_processed"] += units
        return (yield from _forward(self, req, "one")) if self.deps else {"units": units}
