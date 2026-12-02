"""Canonical architecture representation shared by every ArchSim module.

The architecture is a directed graph G = (V, E). Nodes are infrastructure
components, edges are communication relationships. Component-specific
configuration lives in ``config`` and is validated by the component plugin
registered for ``type`` (see ``engine.components.registry``).
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION = "1.0"


class ExecutionMode(str, Enum):
    simulated = "simulated"
    real = "real"
    hybrid = "hybrid"


class EdgeType(str, Enum):
    http = "http"
    rpc = "rpc"
    database_query = "database_query"
    cache_access = "cache_access"
    message_publish = "message_publish"
    message_consume = "message_consume"
    inference = "inference"
    agent_handoff = "agent_handoff"
    tool_call = "tool_call"
    data_transfer = "data_transfer"
    storage_access = "storage_access"
    contains = "contains"  # structural (rack -> server etc.), never on the request path


class Distribution(BaseModel):
    """A configurable random distribution.

    Units are whatever the owning field documents (usually milliseconds or tokens).
    ``cv`` is the coefficient of variation (std / mean) used by normal and lognormal.
    """

    model_config = ConfigDict(title="Distribution", extra="forbid")

    type: Literal["constant", "normal", "lognormal", "exponential", "uniform", "empirical"] = "constant"
    mean: float = 0.0
    cv: float = 0.0
    min: float | None = None
    max: float | None = None
    samples: list[float] | None = None

    @classmethod
    def const(cls, v: float) -> "Distribution":
        return cls(type="constant", mean=v)

    @classmethod
    def lognormal(cls, mean: float, cv: float = 0.5) -> "Distribution":
        return cls(type="lognormal", mean=mean, cv=cv)

    @classmethod
    def exp(cls, mean: float) -> "Distribution":
        return cls(type="exponential", mean=mean)

    @model_validator(mode="after")
    def _check(self) -> "Distribution":
        if self.type == "empirical" and not self.samples:
            raise ValueError("empirical distribution requires samples")
        if self.type == "uniform" and (self.min is None or self.max is None):
            raise ValueError("uniform distribution requires min and max")
        if self.mean < 0:
            raise ValueError("distribution mean must be >= 0")
        return self

    def expected(self) -> float:
        if self.type == "uniform":
            return ((self.min or 0) + (self.max or 0)) / 2
        if self.type == "empirical":
            return sum(self.samples or [0]) / max(1, len(self.samples or []))
        return self.mean


class Position(BaseModel):
    x: float = 0
    y: float = 0


class CircuitBreakerConfig(BaseModel):
    enabled: bool = True
    failure_threshold: float = Field(0.5, ge=0, le=1, description="Error ratio that opens the breaker")
    min_requests: int = Field(20, ge=1)
    window_s: float = Field(10, gt=0)
    open_duration_s: float = Field(5, gt=0)


class EdgeConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    protocol: str = "http"
    network_latency_ms: float = Field(0.5, ge=0, description="One-way propagation latency")
    jitter_ms: float = Field(0.0, ge=0)
    bandwidth_mbps: float = Field(10_000, gt=0)
    reliability: float = Field(1.0, ge=0, le=1, description="Probability a traversal succeeds")
    weight: float = Field(1.0, ge=0, description="Routing weight for weighted/conditional routing")
    order: int = Field(0, description="Call order for sequential dependencies")
    timeout_ms: float | None = Field(None, gt=0)
    retries: int = Field(0, ge=0, le=10)
    retry_backoff_ms: float = Field(50, ge=0)
    circuit_breaker: CircuitBreakerConfig | None = None
    condition: str | None = Field(None, description="Optional routing condition, e.g. 'read', 'write', 'input_tokens>2000'")


class Component(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=128)
    type: str
    schema_version: str = SCHEMA_VERSION
    name: str = ""
    execution_mode: ExecutionMode = ExecutionMode.simulated
    config: dict[str, Any] = Field(default_factory=dict)
    resources: dict[str, Any] = Field(default_factory=dict)
    behaviour: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
    parent_id: str | None = None
    position: Position | None = None
    adapter: dict[str, Any] | None = Field(None, description="Real-execution adapter settings (no secrets)")


class Edge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    source: str
    target: str
    type: EdgeType = EdgeType.http
    config: EdgeConfig = Field(default_factory=EdgeConfig)


class Architecture(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = SCHEMA_VERSION
    id: str | None = None
    name: str = "Untitled architecture"
    description: str = ""
    nodes: list[Component] = Field(default_factory=list)
    edges: list[Edge] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    def node(self, node_id: str) -> Component:
        for n in self.nodes:
            if n.id == node_id:
                return n
        raise KeyError(node_id)

    def node_map(self) -> dict[str, Component]:
        return {n.id: n for n in self.nodes}

    def out_edges(self, node_id: str) -> list[Edge]:
        return sorted((e for e in self.edges if e.source == node_id), key=lambda e: (e.config.order, e.id))

    def in_edges(self, node_id: str) -> list[Edge]:
        return [e for e in self.edges if e.target == node_id]


# ---------------------------------------------------------------------------
# Workloads, failures and simulation configuration
# ---------------------------------------------------------------------------


class TrafficPattern(BaseModel):
    type: Literal["constant", "ramp", "spike", "periodic", "random", "flash_crowd", "custom", "step"] = "constant"
    rps: float = Field(100, ge=0, description="Base requests per second")
    peak_rps: float | None = Field(None, ge=0, description="Peak rate for ramp/spike/periodic/flash_crowd")
    start_s: float = 0
    duration_s: float | None = Field(None, description="Ramp length, spike length or period")
    steps: int = Field(5, ge=1, description="Number of steps for the 'step' pattern")
    noise: float = Field(0.2, ge=0, le=1, description="Relative noise for the 'random' pattern")
    points: list[tuple[float, float]] | None = Field(None, description="Custom (time_s, rps) series, linearly interpolated")


class AIWorkload(BaseModel):
    input_tokens: Distribution = Field(default_factory=lambda: Distribution.lognormal(1500, 0.6))
    output_tokens: Distribution = Field(default_factory=lambda: Distribution.lognormal(300, 0.5))
    multimodal_payload_kb: float = 0


class WorkloadSource(BaseModel):
    id: str = "default"
    name: str = ""
    entry_node: str | None = Field(None, description="Client node id; defaults to every client node")
    mode: Literal["open", "closed"] = "open"
    pattern: TrafficPattern = Field(default_factory=TrafficPattern)
    concurrent_users: int = Field(100, ge=1, description="Closed-loop users")
    think_time_ms: Distribution = Field(default_factory=lambda: Distribution.exp(1000))
    request_size_kb: Distribution = Field(default_factory=lambda: Distribution.const(2))
    response_size_kb: Distribution = Field(default_factory=lambda: Distribution.const(8))
    read_ratio: float = Field(0.8, ge=0, le=1)
    arrival: Literal["poisson", "deterministic"] = "poisson"
    ai: AIWorkload = Field(default_factory=AIWorkload)
    regions: dict[str, float] | None = Field(None, description="Geographic distribution: region -> share")
    replay: list[float] | None = Field(None, description="Recorded arrival timestamps (s) to replay")


class FailureSpec(BaseModel):
    id: str = ""
    kind: Literal["crash", "degrade", "partition", "capacity_loss", "region_failure"] = "crash"
    target: str | None = Field(None, description="Component id (or edge id for partition)")
    region: str | None = None
    at_s: float = 0
    duration_s: float = 30
    latency_multiplier: float = Field(5.0, ge=1)
    capacity_fraction: float = Field(0.5, ge=0, le=1, description="Fraction of capacity lost for capacity_loss")


class SimulationConfig(BaseModel):
    duration_s: float = Field(60, gt=0, le=24 * 3600)
    warmup_s: float = Field(5, ge=0)
    seed: int = 42
    metrics_window_s: float = Field(1.0, gt=0)
    workloads: list[WorkloadSource] = Field(default_factory=list)
    failures: list[FailureSpec] = Field(default_factory=list)
    random_failures: bool = Field(False, description="Enable MTBF-based random failures from component behaviour")
    trace_sample_rate: float = Field(0.01, ge=0, le=1)
    max_inflight: int = Field(200_000, ge=1)
    max_traces: int = Field(60, ge=0)
    record_events: bool = True
