"""AI infrastructure component models: LLMs, GPU inference, embeddings, vector DBs, routers."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from engine.components.base import BaseConfig, ComponentModel, Gen
from engine.components.traditional import ServiceConfig, ServiceModel, _ln
from engine.core.context import Request, SimError
from engine.graph.models import Distribution, Edge, EdgeType
from engine.inference.batching import ReplicaScheduler, Sequence
from engine.inference.model_profiles import build_profile
from engine.metrics.percentiles import Reservoir, summarize
from engine.resources.pool import ResourcePool

GPU_TYPES = {"gpu_server", "inference_server"}


def _kind(sim, node_id: str) -> str:
    """Core model type of a node (variants such as TPU slices behave as GPU servers)."""
    from engine.components import registry  # local import: registry imports this module
    return registry.kind_of(sim.arch.node(node_id).type)


def _record_tokens(sim, model_name: str, cid: str, tin: int, tout: int, hosted: bool) -> None:
    c = sim.metrics.counters
    c["input_tokens"] += tin
    c["output_tokens"] += tout
    c["llm_calls"] += 1
    if hosted:
        c[f"hosted_in:{model_name}"] += tin
        c[f"hosted_out:{model_name}"] += tout


# ---------------------------------------------------------------------------
# GPU inference server
# ---------------------------------------------------------------------------


class SpeculativeDecodingConfig(BaseConfig):
    enabled: bool = False
    mean_accepted_tokens: float = Field(2.5, ge=1, le=16,
                                        description="Average tokens accepted per verification step (draft + 1)")
    draft_overhead: float = Field(0.15, ge=0, le=2, description="Extra step time spent running the draft model")

    @property
    def speedup(self) -> float:
        return self.mean_accepted_tokens / (1 + self.draft_overhead) if self.enabled else 1.0


class GPUServerConfig(BaseConfig):
    gpu_model: str = "H100-SXM"
    gpu_count: int = Field(8, ge=1, le=4096)
    model: str = "llama-3.1-70b"
    precision: Literal["bf16", "fp16", "fp8", "int8", "int4"] = "bf16"
    kv_cache_dtype: Literal["bf16", "fp16", "fp8"] = "bf16"
    tensor_parallel: int = Field(4, ge=1)
    pipeline_parallel: int = Field(1, ge=1)
    max_num_seqs: int = Field(256, ge=1, description="Maximum concurrent sequences per replica")
    scheduling_policy: Literal["continuous_batching", "static_batching"] = "continuous_batching"
    gpu_memory_utilization: float = Field(0.9, gt=0.1, le=1)
    max_queue: int | None = Field(5000, ge=0)
    model_load_s: float = Field(0, ge=0, description="Model loading/warm-up time at start (and after recovery)")
    recovery_load_s: float = Field(90, ge=0)
    decode_efficiency: float = Field(0.6, gt=0, le=1, description="Calibration: fraction of peak HBM bandwidth achieved")
    prefill_mfu: float = Field(0.45, gt=0, le=1, description="Calibration: prefill model FLOPs utilisation")
    decode_mfu: float = Field(0.35, gt=0, le=1)
    step_overhead_ms: float = Field(2.0, ge=0)
    cpu_cores: int = 128
    ram_gb: int = 1024
    network_bandwidth_gbps: float = 400
    hosting: Literal["cloud_rental", "self_hosted"] = "cloud_rental"
    prefix_cache_hit_ratio: float = Field(
        0.0, ge=0, le=0.95,
        description="Share of prompt tokens served from the prefix cache (shared system prompts, multi-turn "
                    "history); those tokens skip prefill compute but still occupy KV cache")
    speculative_decoding: SpeculativeDecodingConfig = Field(default_factory=lambda: SpeculativeDecodingConfig())


class GPUServerModel(ComponentModel):
    type = "gpu_server"
    label = "GPU Inference Server"
    category = "ai"
    icon = "cpu"
    description = ("GPU node serving a self-hosted LLM with continuous batching, prefill/decode, "
                   "KV-cache allocation and tensor parallelism (analytical model).")
    Config = GPUServerConfig
    incoming = {"inference", "http", "rpc"}
    default_incoming_edge = "inference"

    def initialize(self) -> None:
        c = self.cfg
        self.profile = build_profile(
            self.sim.catalog, c.model, c.gpu_model, c.gpu_count, c.tensor_parallel, c.pipeline_parallel,
            c.precision, c.kv_cache_dtype, c.gpu_memory_utilization, c.decode_efficiency, c.prefill_mfu,
            c.decode_mfu, c.step_overhead_ms)
        if not self.profile.fits:
            raise ValueError(f"{self.id}: {self.profile.reason}")
        self.replicas = [ReplicaScheduler(self.env, self.profile, c.max_num_seqs, f"{self.id}/r{i}",
                                          c.scheduling_policy, ready_at=c.model_load_s, owner=self.id,
                                          decode_speedup=c.speculative_decoding.speedup)
                         for i in range(self.profile.replicas)]
        self.ttft = Reservoir(20_000, 3)
        self.tpot = Reservoir(20_000, 4)
        self._prev_tokens = 0
        self._prev_busy = 0.0
        self._ttft_win: list[float] = []

    def pools(self) -> list[ResourcePool]:
        return [r.busy for r in self.replicas]

    def queue_length(self) -> int:
        return sum(len(r.waiting) for r in self.replicas)

    def util_integrals(self) -> tuple[float, float]:
        # utilisation = batch-slot / KV-cache occupancy while stepping (not nvidia-smi busy time)
        return sum(r.occupancy_integral() for r in self.replicas), self.env.now * len(self.replicas)

    def gauges(self) -> dict[str, float]:
        tok = sum(r.tokens_emitted for r in self.replicas)
        d = tok - self._prev_tokens
        self._prev_tokens = tok
        cap = self.profile.kv_capacity_tokens * len(self.replicas)
        kv = sum(r.kv_used for r in self.replicas)
        mem_total = self.profile.replica_memory_bytes * len(self.replicas)
        used = self.profile.weight_bytes * sum(1 for r in self.replicas if r.up) + kv * self.profile.kv_bytes_per_token
        ttft = sum(self._ttft_win) / len(self._ttft_win) * 1000 if self._ttft_win else 0.0
        self._ttft_win = []
        busy = sum(r.busy.snapshot()[0] for r in self.replicas)
        busy_frac = (busy - self._prev_busy) / (self.sim.metrics.window_s * len(self.replicas))
        self._prev_busy = busy
        return {
            "gpu_busy": min(1.0, busy_frac),
            "active_sequences": float(sum(len(r.active) for r in self.replicas)),
            "inference_queue": float(self.queue_length()),
            "kv_cache_util": kv / cap if cap else 0.0,
            "vram_util": used / mem_total if mem_total else 0.0,
            "tokens_per_s": d / self.sim.metrics.window_s,
            "ttft_ms": ttft,
            "replicas_up": float(sum(1 for r in self.replicas if r.up)),
        }

    def summary(self) -> dict[str, Any]:
        return {
            "profile": self.profile.to_dict(),
            "ttft_ms": summarize(self.ttft.values, 1000),
            "tpot_ms": summarize(self.tpot.values, 1000),
            "tokens_generated": sum(r.tokens_emitted for r in self.replicas),
            "prefill_tokens": sum(r.prefill_tokens for r in self.replicas),
            "kv_blocked_iterations": sum(r.kv_blocked_iterations for r in self.replicas),
            "basis": "analytical roofline estimate",
        }

    def fail(self, kind: str = "crash", **kw: Any) -> None:
        if kind == "crash":
            self.up = False
            for r in self.replicas:
                r.fail()
        elif kind == "capacity_loss":
            n = round(len(self.replicas) * kw.get("capacity_fraction", 0.5))
            self._lost = [r for r in self.replicas if r.up][:n]
            for r in self._lost:
                r.fail()
        else:
            super().fail(kind, **kw)

    def recover(self, kind: str = "crash") -> None:
        if kind == "crash":
            self.up = True
            for r in self.replicas:
                r.recover(self.cfg.recovery_load_s)
        elif kind == "capacity_loss":
            for r in getattr(self, "_lost", []):
                r.recover(self.cfg.recovery_load_s)
        else:
            super().recover(kind)

    def handle(self, req: Request, edge: Edge | None) -> Gen:
        tin = max(1, int(req.input_tokens))
        tout = max(1, int(req.output_tokens))
        if self.profile.context_window and tin + tout > self.profile.context_window:
            raise SimError("context_overflow", self.id, f"{tin + tout} tokens > context window")
        ups = [r for r in self.replicas if r.up]
        if not ups:
            raise SimError("unavailable", self.id, "no replicas up")
        if self.cfg.max_queue is not None and self.queue_length() >= self.cfg.max_queue:
            self.stats.rejected += 1
            raise SimError("queue_full", self.id, "inference queue full")
        r = min(ups, key=lambda x: (x.load, self.rng.random()))
        seq = Sequence(req, tin, tout, self.env.now, self.env.event())
        if self.cfg.prefix_cache_hit_ratio:
            seq.cached_tokens = min(tin - 1, int(tin * self.cfg.prefix_cache_hit_ratio))
            self.stats.extra["prefix_cache_tokens"] += seq.cached_tokens
        r.submit(seq)
        yield seq.done
        now = self.env.now
        ttft = (seq.first_token_at or now) - seq.arrived
        self.ttft.add(ttft)
        self._ttft_win.append(ttft)
        if tout > 1 and seq.first_token_at is not None:
            self.tpot.add((now - seq.first_token_at) / (tout - 1))
        q = (seq.admitted_at or now) - seq.arrived
        self.stats.queue_sum += q
        self.stats.queue_waits.add(q)
        self.stats.service_sum += now - (seq.admitted_at or now)
        req.attribute(self.id, queue_s=q, service_s=now - (seq.admitted_at or now))
        _record_tokens(self.sim, self.cfg.model, self.id, tin, tout, hosted=False)
        self.stats.extra["input_tokens"] += tin
        self.stats.extra["output_tokens"] += tout
        return {"ttft_s": ttft, "output_tokens": tout}


# ---------------------------------------------------------------------------
# LLM (hosted API model, or logical model fronting GPU servers)
# ---------------------------------------------------------------------------


class LLMConfig(BaseConfig):
    model: str = "hosted-balanced"
    max_concurrency: int = Field(500, ge=1, description="Provider concurrency / rate limit")
    max_queue: int | None = Field(2000, ge=0)
    ttft_ms: float | None = Field(None, description="Override catalogue base time-to-first-token")
    prefill_tokens_per_s: float | None = None
    decode_tokens_per_s: float | None = None
    input_price_per_m: float | None = None
    output_price_per_m: float | None = None
    latency_cv: float = Field(0.25, ge=0)
    image_tokens: int = Field(0, ge=0, description="Extra input tokens per multimodal payload")


class LLMModel(ComponentModel):
    type = "llm"
    label = "LLM"
    category = "ai"
    icon = "sparkles"
    description = ("Large language model endpoint. Uses hosted latency/price profiles, or delegates to "
                   "connected GPU inference servers when self-hosted.")
    Config = LLMConfig
    incoming = {"inference", "http", "rpc", "tool_call"}
    default_incoming_edge = "inference"

    def initialize(self) -> None:
        self.backends = [e for e in self.deps
                         if _kind(self.sim, e.target) in GPU_TYPES | {"inference_gateway", "llm", "semantic_cache"}]
        self.hosted = not self.backends
        prof = self.sim.catalog.hosted_models.get(self.cfg.model, {}) if self.hosted else {}
        if self.hosted and not prof:
            raise ValueError(f"{self.id}: unknown hosted model '{self.cfg.model}' and no GPU backend connected")
        c = self.cfg
        self.ttft_base = (c.ttft_ms if c.ttft_ms is not None else prof.get("ttft_ms", 400)) / 1000
        self.prefill_tps = c.prefill_tokens_per_s or prof.get("prefill_tokens_per_s", 20000)
        self.decode_tps = c.decode_tokens_per_s or prof.get("decode_tokens_per_s", 80)
        self.pool = ResourcePool(self.env, c.max_concurrency, self.id, c.max_queue)
        self.ttft = Reservoir(20_000, 5)

    def pools(self) -> list[ResourcePool]:
        return [self.pool]

    def summary(self) -> dict[str, Any]:
        return {"mode": "hosted" if self.hosted else "self_hosted", "model": self.cfg.model,
                "ttft_ms": summarize(self.ttft.values, 1000),
                "input_tokens": self.stats.extra["input_tokens"], "output_tokens": self.stats.extra["output_tokens"]}

    def handle(self, req: Request, edge: Edge | None) -> Gen:
        if req.attrs.get("multimodal"):
            req.input_tokens += self.cfg.image_tokens
        if not self.hosted:
            e = self.pick(self.backends, req)
            return (yield from self.sim.call(e, req))
        try:
            yield from self.acquire(self.pool, req)
        except SimError as err:
            if err.kind == "queue_full":
                raise SimError("rate_limited", self.id, "provider rate limit")
            raise
        try:
            tin, tout = max(1, int(req.input_tokens)), max(1, int(req.output_tokens))
            jitter = Distribution.lognormal(1.0, self.cfg.latency_cv)
            ttft = (self.ttft_base + tin / self.prefill_tps) * self.rng.sample(jitter)
            decode = (tout / self.decode_tps) * self.rng.sample(jitter) if self.decode_tps > 0 else 0.0
            yield from self.busy(req, ttft)
            self.ttft.add(ttft)
            yield from self.busy(req, decode)
        finally:
            self.pool.release()
        _record_tokens(self.sim, self.cfg.model, self.id, tin, tout, hosted=True)
        self.stats.extra["input_tokens"] += tin
        self.stats.extra["output_tokens"] += tout
        return {"ttft_s": ttft, "output_tokens": tout}


class MultimodalLLMModel(LLMModel):
    type = "multimodal_llm"
    label = "Multimodal LLM"
    description = "LLM accepting images/audio; payloads add input tokens."
    defaults = {"model": "hosted-frontier", "image_tokens": 1200}


# ---------------------------------------------------------------------------
# Embeddings, rerankers, vector DB
# ---------------------------------------------------------------------------


class EmbeddingConfig(BaseConfig):
    model: str = "hosted-embedding"
    tokens_per_request: Distribution = Field(default_factory=lambda: Distribution.lognormal(60, 0.5))
    replicas: int = Field(1, ge=1)
    max_batch: int = Field(64, ge=1, description="Concurrent requests per replica")
    tokens_per_s_per_replica: float = Field(50_000, gt=0)
    base_latency_ms: Distribution = _ln(8, 0.3)
    max_queue: int | None = 5000
    gpu_model: str | None = Field(None, description="Set when self-hosted on GPUs (for cost/power)")
    gpus_per_replica: int = 0


class EmbeddingModel(ComponentModel):
    type = "embedding_model"
    label = "Embedding Model"
    category = "ai"
    icon = "binary"
    description = "Converts text to vectors; throughput-limited per replica."
    Config = EmbeddingConfig
    incoming = {"inference", "http", "rpc", "tool_call"}
    default_incoming_edge = "inference"

    def initialize(self) -> None:
        self.pool = ResourcePool(self.env, self.cfg.replicas * self.cfg.max_batch, self.id, self.cfg.max_queue)

    def pools(self) -> list[ResourcePool]:
        return [self.pool]

    def handle(self, req: Request, edge: Edge | None) -> Gen:
        tokens = max(1, int(self.rng.sample(self.cfg.tokens_per_request)))
        yield from self.acquire(self.pool, req)
        try:
            # tokens/s is shared by the requests concurrently batched on a replica
            share = self.cfg.tokens_per_s_per_replica / max(1, self.cfg.max_batch)
            yield from self.busy(req, self.sample_ms(self.cfg.base_latency_ms) + tokens / share)
        finally:
            self.pool.release()
        self.sim.metrics.counters["embedding_tokens"] += tokens
        if self.cfg.model in self.sim.catalog.hosted_models:
            self.sim.metrics.counters[f"hosted_in:{self.cfg.model}"] += tokens
        return {}


class VectorDBConfig(BaseConfig):
    vectors_millions: float = Field(10, ge=0)
    dimensions: int = Field(1536, ge=1)
    index_type: Literal["hnsw", "ivf", "flat"] = "hnsw"
    top_k: int = Field(10, ge=1)
    query_latency_ms: Distribution = _ln(6, 0.5)
    replicas: int = Field(1, ge=1)
    concurrency_per_replica: int = Field(32, ge=1)
    max_queue: int | None = 10_000
    instance_type: str = "vector-16vcpu"


class VectorDBModel(ComponentModel):
    type = "vector_db"
    label = "Vector Database"
    category = "ai"
    icon = "boxes"
    description = "ANN search. Latency grows with index size (log for HNSW/IVF, linear for flat) and top_k."
    Config = VectorDBConfig
    incoming = {"database_query", "tool_call", "http", "rpc", "storage_access"}
    default_incoming_edge = "database_query"

    def initialize(self) -> None:
        c = self.cfg
        self.pool = ResourcePool(self.env, c.replicas * c.concurrency_per_replica, self.id, c.max_queue)
        import math
        n = max(1.0, c.vectors_millions)
        if c.index_type == "flat":
            self.scale = n
        else:
            self.scale = 1 + math.log10(n) * (0.5 if c.index_type == "hnsw" else 0.8)
        self.scale *= (1 + (c.top_k - 10) / 100) * (c.dimensions / 1536) ** 0.5

    def pools(self) -> list[ResourcePool]:
        return [self.pool]

    def summary(self) -> dict[str, Any]:
        c = self.cfg
        return {"index_memory_gb": c.vectors_millions * 1e6 * c.dimensions * 4 * 1.5 / 1e9, "latency_scale": self.scale}

    def handle(self, req: Request, edge: Edge | None) -> Gen:
        yield from self.acquire(self.pool, req)
        try:
            yield from self.busy(req, self.sample_ms(self.cfg.query_latency_ms) * self.scale)
        finally:
            self.pool.release()
        return {}


# ---------------------------------------------------------------------------
# Routers, gateways and pipelines (service variants)
# ---------------------------------------------------------------------------


class ModelRouterConfig(ServiceConfig):
    routing: Literal["sequential", "one", "parallel", "none"] = "one"
    blocking_io: bool = False
    workers_per_replica: int = 10_000
    service_time_ms: Distribution = _ln(1, 0.3)
    instance_type: str = "general-2vcpu"


class ModelRouterModel(ServiceModel):
    type = "model_router"
    label = "Model Router"
    category = "ai"
    icon = "git-branch"
    description = "Routes each inference request to one model by weight or edge condition (e.g. input_tokens>2000)."
    Config = ModelRouterConfig
    incoming = {"inference", "http", "rpc"}
    default_incoming_edge = "inference"


class InferenceGatewayModel(ModelRouterModel):
    type = "inference_gateway"
    label = "Inference Gateway"
    description = "Front door for inference: auth, routing and load balancing across model servers."

    def downstream(self, req: Request) -> Gen:
        # least-loaded routing across backends that match
        cands = self.matching(self.deps, req)
        if not cands:
            return {}
        e = min(cands, key=lambda x: (self.sim.models[x.target].queue_length() + self.sim.models[x.target].inflight,
                                      self.rng.random()))
        return (yield from self.sim.call(e, req))


class RAGPipelineConfig(ServiceConfig):
    routing: Literal["sequential", "one", "parallel", "none"] = "sequential"
    blocking_io: bool = False
    workers_per_replica: int = 1000
    service_time_ms: Distribution = _ln(2, 0.3)
    retrieved_context_tokens: int = Field(2000, ge=0, description="Tokens added to the prompt from retrieval")


class RAGPipelineModel(ServiceModel):
    type = "rag_pipeline"
    label = "RAG Pipeline"
    category = "ai"
    icon = "workflow"
    description = "Calls dependencies in edge order (embed -> retrieve -> rerank -> generate); adds retrieved context."
    Config = RAGPipelineConfig
    incoming = {"http", "rpc", "tool_call", "inference"}

    def downstream(self, req: Request) -> Gen:
        for e in self.matching(self.deps, req):
            if _kind(self.sim, e.target) in ("llm", "multimodal_llm", "gpu_server", "model_router",
                                             "inference_gateway", "semantic_cache"):
                sub = req.child(self.sim.next_id(), input_tokens=req.input_tokens + self.cfg.retrieved_context_tokens)
                yield from self.sim.call(e, sub)
            else:
                yield from self.sim.call(e, req)
        return {}
