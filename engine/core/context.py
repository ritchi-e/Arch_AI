"""Request context, errors and lifecycle states shared by the engine."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class RequestState(str, Enum):
    CREATED = "REQUEST_CREATED"
    ARRIVED = "REQUEST_ARRIVED"
    QUEUED = "QUEUE_ENTERED"
    ALLOCATED = "RESOURCE_ALLOCATED"
    PROCESSING = "PROCESSING_STARTED"
    PROCESSED = "PROCESSING_COMPLETED"
    NEXT = "NEXT_COMPONENT"
    COMPLETED = "REQUEST_COMPLETED"
    WAITING = "WAITING"
    RETRYING = "RETRYING"
    FAILED = "FAILED"
    TIMED_OUT = "TIMED_OUT"
    CANCELLED = "CANCELLED"


RETRYABLE = {"unavailable", "timeout", "network", "queue_full", "rate_limited", "failed"}


class SimError(Exception):
    """A request-level failure inside the simulation (never a programming error)."""

    def __init__(self, kind: str, component: str, detail: str = ""):
        super().__init__(f"{kind}@{component}{': ' + detail if detail else ''}")
        self.kind = kind
        self.component = component
        self.detail = detail

    @property
    def retryable(self) -> bool:
        return self.kind in RETRYABLE


@dataclass
class Span:
    component: str
    start: float
    end: float | None = None
    queue_s: float = 0.0
    status: str = "ok"
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "component": self.component,
            "start_ms": round(self.start * 1000, 3),
            "end_ms": round((self.end if self.end is not None else self.start) * 1000, 3),
            "queue_ms": round(self.queue_s * 1000, 3),
            "status": self.status,
            "detail": self.detail,
        }


@dataclass
class Request:
    id: int
    correlation_id: str
    workload_id: str
    created_at: float
    op: str = "read"  # read | write | ai
    size_kb: float = 2.0
    response_kb: float = 8.0
    input_tokens: int = 0
    output_tokens: int = 0
    attrs: dict[str, Any] = field(default_factory=dict)
    sampled: bool = False
    spans: list[Span] = field(default_factory=list)
    # component id -> [queue_seconds, service_seconds]
    attribution: dict[str, list[float]] = field(default_factory=dict)
    retries: int = 0
    region: str | None = None

    def attribute(self, component: str, queue_s: float = 0.0, service_s: float = 0.0) -> None:
        a = self.attribution.get(component)
        if a is None:
            self.attribution[component] = [queue_s, service_s]
        else:
            a[0] += queue_s
            a[1] += service_s

    def child(self, new_id: int, **overrides: Any) -> "Request":
        """Create a sub-request (e.g. an LLM call made by an agent) sharing the correlation id."""
        r = Request(
            id=new_id,
            correlation_id=self.correlation_id,
            workload_id=self.workload_id,
            created_at=overrides.pop("created_at", self.created_at),
            op=self.op,
            size_kb=self.size_kb,
            response_kb=self.response_kb,
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            attrs=dict(self.attrs),
            sampled=self.sampled,
            region=self.region,
        )
        r.spans = self.spans  # share the trace
        r.attribution = self.attribution
        for k, v in overrides.items():
            setattr(r, k, v)
        return r
