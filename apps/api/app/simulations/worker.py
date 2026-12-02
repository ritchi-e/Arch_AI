"""Simulation worker entry point.

Runs in a separate process (default) so simulations never execute inside the API
request lifecycle. It only depends on the engine and adapters, never on the API.
"""
from __future__ import annotations

import time
import traceback
from typing import Any


def worker_main(run_id: str, arch_json: dict, cfg_json: dict, opts: dict, q: Any, cancel: Any, pause: Any) -> None:
    from engine.catalog import default_catalog
    from engine.core.replications import run_replications
    from engine.core.simulator import Simulation, SimulationCancelled, SimulationInvalid
    from engine.economics.calculator import EconomicsAssumptions, estimate_costs
    from engine.graph.models import Architecture, SimulationConfig

    try:
        arch = Architecture(**arch_json)
        cfg = SimulationConfig(**cfg_json)
        catalog = default_catalog().with_overrides(opts.get("catalog_overrides"))
        measurements = None
        if opts.get("execution_mode") in ("real", "hybrid"):
            if not opts.get("approved_real_execution"):
                raise PermissionError("real execution was not approved")
            import asyncio

            from adapters.hybrid import real_components, run_hybrid
            if real_components(arch):
                q.put(("status", {"stage": "measuring real components"}))
                out = asyncio.run(run_hybrid(arch, True, opts.get("real_requests", 30), opts.get("real_concurrency", 4),
                                             on_progress=lambda m: q.put(("status", m))))
                measurements = out["measurements"]
                arch = out["derived_architecture"]
        state = {"last": 0.0, "events": [], "ok": 0.0, "err": 0.0}

        def progress(p: dict) -> None:
            if cancel.is_set():
                raise SimulationCancelled()
            while pause.is_set():
                time.sleep(0.2)
                if cancel.is_set():
                    raise SimulationCancelled()
            state["events"] += p.pop("events", [])
            g = p.get("global", {})
            state["ok"] += g.get("throughput_rps", 0.0) * cfg.metrics_window_s
            state["err"] += g.get("error_rps", 0.0) * cfg.metrics_window_s
            now = time.time()
            if now - state["last"] >= 0.25 or p["progress"] >= 1.0:
                p["events"] = state["events"]
                # requests finished since the previous message (batched across throttled windows)
                p["requests"] = {"completed": round(state["ok"]), "failed": round(state["err"])}
                state["events"] = []
                state["ok"] = state["err"] = 0.0
                state["last"] = now
                q.put(("progress", p))

        q.put(("status", {"stage": "simulating"}))
        result = Simulation(arch, cfg, catalog, progress).run()
        result["costs"] = estimate_costs(arch, result, EconomicsAssumptions(**(opts.get("economics") or {})), catalog)
        if measurements:
            result["measurements"] = measurements
            result["derived_architecture"] = arch.model_dump(mode="json")
        n = int(opts.get("replications") or 1)
        if n > 1:
            q.put(("status", {"stage": f"running {n} replications"}))
            result["replications"] = run_replications(arch, cfg, n, catalog=catalog)
        q.put(("done", result))
    except SimulationCancelled:
        q.put(("cancelled", None))
    except SimulationInvalid as e:
        q.put(("error", {"message": f"invalid architecture: {e}", "validation": e.report.to_dict()}))
    except Exception as e:  # noqa: BLE001 - reported to the user, never crashes the API
        q.put(("error", {"message": f"{type(e).__name__}: {e}", "traceback": traceback.format_exc()[-4000:]}))
