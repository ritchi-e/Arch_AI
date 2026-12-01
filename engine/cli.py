"""Command-line interface: run simulations from scripts without the API or UI.

    archsim validate examples/first_experiment.json
    archsim run examples/first_experiment.json --rps 800 --duration 60 --out result.json
    archsim replicate examples/first_experiment.json -n 5
    archsim cost examples/gpu_serving.json --result result.json
    archsim analyse examples/first_experiment.json --result result.json
"""
from __future__ import annotations

import argparse
import json
import sys

from engine.analysis.advisor import recommend, review_architecture
from engine.core.replications import run_replications
from engine.core.simulator import Simulation, SimulationInvalid
from engine.economics.calculator import EconomicsAssumptions, estimate_costs
from engine.graph.models import Architecture, SimulationConfig
from engine.graph.validator import validate_architecture


def _load_arch(path: str) -> tuple[Architecture, dict]:
    with open(path) as f:
        data = json.load(f)
    sim_cfg = data.pop("simulation", {}) if isinstance(data, dict) else {}
    return Architecture(**data), sim_cfg


def _config(args, base: dict) -> SimulationConfig:
    cfg = dict(base)
    if args.config:
        with open(args.config) as f:
            cfg.update(json.load(f))
    if getattr(args, "duration", None):
        cfg["duration_s"] = args.duration
    if getattr(args, "seed", None) is not None:
        cfg["seed"] = args.seed
    c = SimulationConfig(**cfg)
    if getattr(args, "rps", None):
        for w in c.workloads:  # --rps means a constant offered load, replacing the file's pattern shape
            w.pattern.type = "constant"
            w.pattern.rps = args.rps
    return c


def _print_summary(res: dict) -> None:
    s = res["summary"]
    lat = s["latency_ms"]
    print(f"requests={s['requests']}  throughput={s['throughput_rps']:.1f}/s  errors={s['error_rate']:.2%}")
    print(f"latency ms  p50={lat['p50']:.1f}  p95={lat['p95']:.1f}  p99={lat['p99']:.1f}  max={lat['max']:.1f}")
    print(f"simulated {res['run']['duration_s']}s in {s['wall_clock_s']:.2f}s wall clock")
    print("\ncomponent              util   queue_pk  q_wait_p95ms  errors")
    for cid, c in res["components"].items():
        print(f"{cid[:22]:22} {c['utilisation_avg']:5.0%}  {c['queue_peak']:8.0f}  {c['queue_wait_ms']['p95']:12.1f}  {c['errors']}")
    if res["bottlenecks"]:
        print("\nbottlenecks:")
        for b in res["bottlenecks"][:5]:
            tag = " (root cause)" if b.get("likely_root_cause") else ""
            print(f"  {b['component_id']}: {', '.join(b['reasons'])}{tag}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="archsim")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("validate", "run", "replicate", "cost", "analyse"):
        sp = sub.add_parser(name)
        sp.add_argument("architecture")
        sp.add_argument("--config")
        sp.add_argument("--duration", type=float)
        sp.add_argument("--seed", type=int)
        sp.add_argument("--rps", type=float, help="constant offered load (req/s) for every workload")
        sp.add_argument("--out")
        sp.add_argument("--result")
        sp.add_argument("-n", type=int, default=5)
        sp.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    arch, base = _load_arch(args.architecture)

    if args.cmd == "validate":
        rep = validate_architecture(arch, for_simulation=True)
        print(json.dumps(rep.to_dict(), indent=2))
        return 0 if rep.valid else 1
    result = None
    if args.result:
        with open(args.result) as f:
            result = json.load(f)
    if args.cmd == "run":
        try:
            res = Simulation(arch, _config(args, base)).run()
        except SimulationInvalid as e:
            print("invalid architecture:", e, file=sys.stderr)
            return 1
        res["costs"] = estimate_costs(arch, res)
        if args.out:
            with open(args.out, "w") as f:
                json.dump(res, f)
        if args.json:
            print(json.dumps(res["summary"], indent=2))
        else:
            _print_summary(res)
            print(f"\nestimated cost: ${res['costs']['hourly_cost']:.2f}/h  ${res['costs']['monthly_cost']:,.0f}/month")
        return 0
    if args.cmd == "replicate":
        out = run_replications(arch, _config(args, base), args.n)
        for k, v in out["metrics"].items():
            print(f"{k:18} mean={v['mean']:.3f}  95% CI=[{v['low']:.3f}, {v['high']:.3f}]  n={v['n']}")
        return 0
    if args.cmd == "cost":
        print(json.dumps(estimate_costs(arch, result, EconomicsAssumptions()), indent=2, default=str))
        return 0
    if args.cmd == "analyse":
        print(json.dumps({"review": review_architecture(arch),
                          "recommendations": recommend(arch, result) if result else []}, indent=2, default=str))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
