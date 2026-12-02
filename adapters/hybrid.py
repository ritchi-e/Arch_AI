"""Hybrid execution: measure real components, then simulate with measured behaviour.

Workflow ("measure-then-simulate"):

1. Every component with ``execution_mode`` ``real``/``hybrid`` and adapter settings is
   deployed through its adapter and exercised with N real requests at a bounded
   concurrency (real wall-clock time).
2. Measurements are summarised and labelled ``measured``.
3. A derived architecture is built in which those components use *empirical*
   distributions fitted to the measurements (``metadata.provenance =
   "measured-derived"``), so hypothetical load and capacity can be explored in
   virtual time.

The boundary is explicit: a real component is never also allocated simulated
resources for the same request. Measurements should exclude dependencies that
remain simulated (point the real service at stubs), otherwise they are double-counted.
"""
from __future__ import annotations

import asyncio
import copy
import time
from typing import Any, Callable

import adapters.docker  # noqa: F401  (register adapters)
import adapters.http  # noqa: F401
import adapters.kafka  # noqa: F401
import adapters.kubernetes  # noqa: F401
import adapters.langgraph  # noqa: F401
import adapters.postgres  # noqa: F401
import adapters.ray  # noqa: F401
import adapters.redis  # noqa: F401
import adapters.vllm  # noqa: F401
from adapters.base import AdapterError, Measurement, create_adapter, find_inline_secrets
from engine.graph.models import Architecture, ExecutionMode
from engine.metrics.percentiles import summarize

LLM_TYPES = {"llm", "multimodal_llm"}
GPU_TYPES = {"gpu_server", "inference_server", "gpu_instance"}


def real_components(arch: Architecture) -> list:
    return [n for n in arch.nodes if n.execution_mode != ExecutionMode.simulated and n.adapter]


def check_adapter_settings(arch: Architecture) -> list[str]:
    problems = []
    for n in real_components(arch):
        for path in find_inline_secrets(n.adapter or {}):
            problems.append(f"{n.id}: adapter.{path} looks like an inline secret; use '{path}_env' with an "
                            "environment variable name instead")
    return problems


async def measure_component(node, n_requests: int = 50, concurrency: int = 4,
                            request_fn: Callable[[int], dict] | None = None,
                            max_wall_s: float = 300) -> dict[str, Any]:
    adapter = create_adapter(node.id, node.adapter or {})
    started = time.time()
    await adapter.deploy(node.model_dump(mode="json"), node.config)
    results: list[Measurement] = []
    sem = asyncio.Semaphore(max(1, concurrency))
    try:
        healthy = await adapter.health_check()

        async def one(i: int) -> None:
            async with sem:
                if time.time() - started > max_wall_s:
                    return
                req = request_fn(i) if request_fn else {"id": i, "op": "read" if i % 5 else "write"}
                results.append(await adapter.execute(req, {"component": node.id}))

        await asyncio.gather(*(one(i) for i in range(n_requests)))
        metrics = await adapter.collect_metrics()
    finally:
        await adapter.shutdown()
    ok = [m for m in results if m.ok]
    out: dict[str, Any] = {
        "component_id": node.id, "adapter": adapter.kind, "provenance": "measured", "healthy": healthy,
        "requests": len(results), "errors": len(results) - len(ok),
        "error_rate": (len(results) - len(ok)) / len(results) if results else 0.0,
        "latency_ms": summarize([m.latency_s for m in ok], 1000),
        "latency_samples_ms": [round(m.latency_s * 1000, 3) for m in ok][:2000],
        "concurrency": concurrency, "wall_s": time.time() - started, "adapter_metrics": metrics,
        "error_examples": [m.error for m in results if not m.ok][:5],
    }
    ttfts = [m.ttft_s for m in ok if m.ttft_s is not None]
    if ttfts:
        out["ttft_ms"] = summarize(ttfts, 1000)
        tpots = [m.extra["tpot_s"] for m in ok if "tpot_s" in m.extra]
        out["tpot_ms"] = summarize(tpots, 1000)
        toks = [m.output_tokens or 0 for m in ok]
        out["output_tokens_per_request"] = sum(toks) / len(toks)
    return out


def derive_architecture(arch: Architecture, measurements: dict[str, dict[str, Any]]) -> Architecture:
    """Return a copy of ``arch`` whose real components use measured-derived parameters."""
    data = copy.deepcopy(arch.model_dump(mode="json"))
    for n in data["nodes"]:
        m = measurements.get(n["id"])
        if not m or not m.get("latency_samples_ms"):
            continue
        n.setdefault("metadata", {})["provenance"] = "measured-derived"
        n["metadata"]["measurement"] = {k: m[k] for k in ("requests", "error_rate", "latency_ms", "concurrency")}
        samples = m["latency_samples_ms"]
        if n["type"] in LLM_TYPES and "ttft_ms" in m:
            tpot = m["tpot_ms"]["p50"] / 1000
            n["config"]["ttft_ms"] = m["ttft_ms"]["p50"]
            n["config"]["decode_tokens_per_s"] = 1 / tpot if tpot > 0 else None
            n["config"]["prefill_tokens_per_s"] = 1e9  # TTFT measured end-to-end at the measured prompt size
            n["config"]["max_concurrency"] = max(1, int(m["concurrency"]))
        elif n["type"] in GPU_TYPES and "tpot_ms" in m:
            # keep the analytical model but record the measured calibration evidence
            n["metadata"]["calibration_hint"] = {"measured_tpot_ms_p50": m["tpot_ms"]["p50"],
                                                 "measured_ttft_ms_p50": m["ttft_ms"]["p50"]}
        elif "service_time_ms" in _schema_fields(n["type"]):
            n["config"]["service_time_ms"] = {"type": "empirical", "samples": samples}
            n["config"]["write_service_time_ms"] = None
        else:
            n["metadata"]["provenance"] = "simulated (measurement recorded, no compatible parameter)"
        n["execution_mode"] = "simulated"
    return Architecture(**data)


def _schema_fields(t: str) -> set[str]:
    from engine.components import registry
    return set(registry.get(t).Config.model_fields)


async def run_hybrid(arch: Architecture, approved: bool, n_requests: int = 50, concurrency: int = 4,
                     on_progress: Callable[[dict], None] | None = None) -> dict[str, Any]:
    if not approved:
        raise AdapterError("real execution requires explicit user approval")
    problems = check_adapter_settings(arch)
    if problems:
        raise AdapterError("; ".join(problems))
    measurements: dict[str, dict[str, Any]] = {}
    for n in real_components(arch):
        if on_progress:
            on_progress({"stage": "measuring", "component": n.id})
        try:
            measurements[n.id] = await measure_component(n, n_requests, concurrency)
        except AdapterError as e:
            measurements[n.id] = {"component_id": n.id, "provenance": "measured", "error": str(e)}
    return {"measurements": measurements, "derived_architecture": derive_architecture(arch, measurements)}
