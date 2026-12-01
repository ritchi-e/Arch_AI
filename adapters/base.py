"""Real-execution adapter interface.

Adapters execute requests against REAL software (HTTP services, Redis, Postgres,
LangGraph agents, vLLM servers, containers) and return measurements. They never
touch simulated resources: the boundary between real and simulated components
is explicit (see ``adapters.hybrid``).

Security rules enforced here and in the API:
* adapters only run when the user explicitly approves real execution for the run;
* secrets are never stored in architecture JSON - adapter settings reference
  environment variable *names* (``*_env`` keys) that are resolved at execution time;
* every call has a timeout; containers get CPU/memory/pid limits and no host access.
"""
from __future__ import annotations

import os
import time
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import Any


class AdapterError(Exception):
    pass


@dataclass
class Measurement:
    ok: bool
    latency_s: float
    started_at: float = field(default_factory=time.time)
    ttft_s: float | None = None
    output_tokens: int | None = None
    input_tokens: int | None = None
    error: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def resolve_secret_refs(settings: dict[str, Any]) -> dict[str, Any]:
    """Replace ``{"x_env": "VAR"}`` entries with ``{"x": os.environ["VAR"]}`` at execution time."""
    out: dict[str, Any] = {}
    for k, v in settings.items():
        if isinstance(v, dict):
            out[k] = resolve_secret_refs(v)
        elif k.endswith("_env") and isinstance(v, str):
            if v not in os.environ:
                raise AdapterError(f"environment variable {v} (for {k[:-4]}) is not set")
            out[k[:-4]] = os.environ[v]
        else:
            out[k] = v
    return out


SECRET_KEYS = {"password", "token", "api_key", "secret", "authorization"}


def find_inline_secrets(settings: dict[str, Any], prefix: str = "") -> list[str]:
    hits = []
    for k, v in (settings or {}).items():
        path = f"{prefix}{k}"
        if isinstance(v, dict):
            hits += find_inline_secrets(v, path + ".")
        elif any(s in k.lower() for s in SECRET_KEYS) and not k.endswith("_env"):
            hits.append(path)
    return hits


class ExecutionAdapter(ABC):
    kind: str = ""

    def __init__(self, component_id: str, settings: dict[str, Any]):
        self.component_id = component_id
        self.raw_settings = settings or {}
        self.settings: dict[str, Any] = {}
        self.timeout_s = float(self.raw_settings.get("timeout_s", 30))

    async def deploy(self, component: dict[str, Any], config: dict[str, Any]) -> None:
        self.settings = resolve_secret_refs(self.raw_settings)

    @abstractmethod
    async def execute(self, request: dict[str, Any], context: dict[str, Any]) -> Measurement: ...

    async def collect_metrics(self) -> dict[str, Any]:
        return {}

    async def health_check(self) -> bool:
        return True

    async def shutdown(self) -> None:
        return None


_ADAPTERS: dict[str, type[ExecutionAdapter]] = {}


def register_adapter(cls: type[ExecutionAdapter]) -> type[ExecutionAdapter]:
    _ADAPTERS[cls.kind] = cls
    return cls


def create_adapter(component_id: str, settings: dict[str, Any]) -> ExecutionAdapter:
    kind = (settings or {}).get("kind")
    if kind not in _ADAPTERS:
        raise AdapterError(f"unknown adapter kind {kind!r}; available: {', '.join(sorted(_ADAPTERS))}")
    return _ADAPTERS[kind](component_id, settings)


def available_adapters() -> list[str]:
    return sorted(_ADAPTERS)
