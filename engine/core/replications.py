"""Repeated runs with different seeds to estimate variability and confidence intervals."""
from __future__ import annotations

from typing import Any

from engine.graph.models import Architecture, SimulationConfig
from engine.metrics.percentiles import mean_ci95

KEYS = {
    "throughput_rps": lambda r: r["summary"]["throughput_rps"],
    "error_rate": lambda r: r["summary"]["error_rate"],
    "latency_p50_ms": lambda r: r["summary"]["latency_ms"]["p50"],
    "latency_p95_ms": lambda r: r["summary"]["latency_ms"]["p95"],
    "latency_p99_ms": lambda r: r["summary"]["latency_ms"]["p99"],
}


def run_replications(arch: Architecture, config: SimulationConfig, n: int = 5, **kw: Any) -> dict[str, Any]:
    from engine.core.simulator import Simulation

    samples: dict[str, list[float]] = {k: [] for k in KEYS}
    seeds = []
    for i in range(n):
        cfg = config.model_copy(update={"seed": config.seed + i})
        res = Simulation(arch, cfg, **kw).run()
        seeds.append(cfg.seed)
        for k, f in KEYS.items():
            samples[k].append(f(res))
    return {"replications": n, "seeds": seeds, "metrics": {k: mean_ci95(v) for k, v in samples.items()},
            "samples": samples}
