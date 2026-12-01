import math

import pytest

from engine.analysis.advisor import compare_results, generate_experiments, recommend, review_architecture
from engine.analysis.patch import apply_patch
from engine.catalog import default_catalog
from engine.core.replications import run_replications
from engine.core.simulator import Simulation, SimulationInvalid, simulate
from engine.economics.calculator import EconomicsAssumptions, estimate_costs
from engine.graph.models import Architecture, SimulationConfig
from engine.graph.validator import validate_architecture
from engine.inference.model_profiles import build_profile, performance_estimate
from engine.templates import TEMPLATES, get_template


def single_server(rps, mean_ms, cv=1.0, dist="exponential", workers=1):
    return Architecture(nodes=[
        {"id": "c", "type": "client"},
        {"id": "s", "type": "app_server", "config": {"workers_per_replica": workers, "max_queue": None,
                                                      "service_time_ms": {"type": dist, "mean": mean_ms, "cv": cv}}}],
        edges=[{"id": "e", "source": "c", "target": "s", "config": {"network_latency_ms": 0}}]), \
        SimulationConfig(duration_s=600, warmup_s=50, seed=7, workloads=[{"id": "w", "pattern": {"rps": rps}}])


def test_mm1_matches_queueing_theory():
    # M/M/1 with lambda=80/s, mu=100/s: W = 1/(mu-lambda) = 50 ms, rho = 0.8
    arch, cfg = single_server(80, 10)
    r = Simulation(arch, cfg).run()
    w = r["summary"]["latency_ms"]["mean"]
    assert w == pytest.approx(50, rel=0.12)
    assert r["components"]["s"]["utilisation_avg"] == pytest.approx(0.8, abs=0.04)
    # Little's law on the server: L = lambda * W
    assert r["summary"]["throughput_rps"] == pytest.approx(80, rel=0.05)


def test_reproducible_with_same_seed():
    arch, cfg = single_server(50, 10)
    cfg.duration_s = 60
    a, b = Simulation(arch, cfg).run(), Simulation(arch, cfg).run()
    assert a["summary"]["latency_ms"] == b["summary"]["latency_ms"]
    cfg2 = cfg.model_copy(update={"seed": 8})
    c = Simulation(arch, cfg2).run()
    assert c["summary"]["latency_ms"]["p99"] != a["summary"]["latency_ms"]["p99"]


def test_saturation_and_capacity_effect():
    arch = Architecture(**{k: v for k, v in get_template("first_experiment").items() if k != "simulation"})
    cfg = SimulationConfig(duration_s=40, warmup_s=5, workloads=[{"id": "w", "pattern": {"rps": 1500}}])
    r = Simulation(arch, cfg).run()
    assert r["summary"]["latency_ms"]["p99"] > 500
    top = r["bottlenecks"][0]
    assert top["component_id"].startswith("app")
    recs = recommend(arch, r)
    scale = [x for x in recs if x["type"] == "scale_out"]
    assert scale
    patched = apply_patch(arch, [op for x in scale for op in x["patch"]])
    r2 = Simulation(patched, cfg).run()
    assert r2["summary"]["latency_ms"]["p99"] < r["summary"]["latency_ms"]["p99"] / 5
    cmp = compare_results(r, r2)
    assert cmp["latency_ms"]["p99"]["delta"] < 0 and cmp["same_seed"]


def test_cache_reduces_database_load():
    base = {"nodes": [{"id": "c", "type": "client"},
                      {"id": "app", "type": "app_server", "config": {"replicas": 4, "workers_per_replica": 64}},
                      {"id": "db", "type": "postgres"}],
            "edges": [{"id": "e1", "source": "c", "target": "app"},
                      {"id": "e2", "source": "app", "target": "db", "type": "database_query"}]}
    cfg = SimulationConfig(duration_s=30, warmup_s=2, workloads=[{"id": "w", "read_ratio": 1.0, "pattern": {"rps": 500}}])
    no_cache = simulate(base, cfg)
    with_cache = dict(base)
    with_cache["nodes"] = base["nodes"] + [{"id": "r", "type": "redis", "config": {"hit_ratio": 0.9}}]
    with_cache["edges"] = base["edges"] + [{"id": "e3", "source": "app", "target": "r", "type": "cache_access",
                                            "config": {"order": -1}}]
    cached = simulate(with_cache, cfg)
    ratio = cached["components"]["db"]["arrivals"] / no_cache["components"]["db"]["arrivals"]
    assert ratio == pytest.approx(0.1, abs=0.03)


def test_parallel_agents_use_critical_path():
    def arch(pattern):
        return Architecture(nodes=[
            {"id": "c", "type": "client"},
            {"id": "o", "type": "agent_orchestrator", "config": {"pattern": pattern}},
            {"id": "a1", "type": "ai_agent", "config": {"model_calls": {"type": "constant", "mean": 1},
                                                         "output_tokens": {"type": "constant", "mean": 60}}},
            {"id": "a2", "type": "ai_agent", "config": {"model_calls": {"type": "constant", "mean": 1},
                                                         "output_tokens": {"type": "constant", "mean": 60}}},
            {"id": "llm", "type": "llm", "config": {"model": "hosted-small", "latency_cv": 0}}],
            edges=[{"id": "e0", "source": "c", "target": "o"},
                   {"id": "e1", "source": "o", "target": "a1", "type": "agent_handoff"},
                   {"id": "e2", "source": "o", "target": "a2", "type": "agent_handoff"},
                   {"id": "e3", "source": "a1", "target": "llm", "type": "inference"},
                   {"id": "e4", "source": "a2", "target": "llm", "type": "inference"}])
    cfg = SimulationConfig(duration_s=30, warmup_s=1, workloads=[{"id": "w", "pattern": {"rps": 2},
                           "ai": {"input_tokens": {"type": "constant", "mean": 500}}}])
    seq = Simulation(arch("sequential"), cfg).run()["summary"]["latency_ms"]["mean"]
    par = Simulation(arch("parallel"), cfg).run()["summary"]["latency_ms"]["mean"]
    assert par == pytest.approx(seq / 2, rel=0.1)


def test_failure_injection_and_recovery():
    arch = Architecture(**{k: v for k, v in get_template("first_experiment").items() if k != "simulation"})
    cfg = SimulationConfig(duration_s=60, warmup_s=1, workloads=[{"id": "w", "pattern": {"rps": 300}}],
                           failures=[{"kind": "crash", "target": "db", "at_s": 20, "duration_s": 10}])
    r = Simulation(arch, cfg).run()
    assert r["summary"]["failed"] > 0
    assert r["summary"]["failure_kinds"].get("unavailable", 0) > 0
    types = [e["type"] for e in r["events"]]
    assert "component.failed" in types and "component.recovered" in types
    errs = r["timeseries"]["global"]["error_rps"]
    assert sum(errs[45:]) == 0  # recovered


def test_lb_routes_around_crashed_backend():
    arch = Architecture(**{k: v for k, v in get_template("first_experiment").items() if k != "simulation"})
    cfg = SimulationConfig(duration_s=60, warmup_s=1, workloads=[{"id": "w", "pattern": {"rps": 300}}],
                           failures=[{"kind": "crash", "target": "app1", "at_s": 10, "duration_s": 40}])
    r = Simulation(arch, cfg).run()
    assert r["summary"]["error_rate"] < 0.01  # passive health check + retry on another backend


def test_circuit_breaker_and_retries():
    arch = Architecture(nodes=[{"id": "c", "type": "client"},
                               {"id": "a", "type": "app_server"},
                               {"id": "b", "type": "microservice", "behaviour": {"error_rate": 0.6}}],
                        edges=[{"id": "e1", "source": "c", "target": "a"},
                               {"id": "e2", "source": "a", "target": "b",
                                "config": {"retries": 2, "circuit_breaker": {"min_requests": 10}}}])
    r = Simulation(arch, SimulationConfig(duration_s=20, workloads=[{"id": "w", "pattern": {"rps": 100}}])).run()
    assert r["edges"]["e2"].get("retries", 0) > 0
    assert any(e["type"] == "circuit.opened" for e in r["events"])
    assert r["summary"]["failure_kinds"].get("circuit_open", 0) > 0


def test_kafka_consumer_lag():
    arch = Architecture(nodes=[{"id": "c", "type": "client"},
                               {"id": "api", "type": "app_server", "config": {"replicas": 2}},
                               {"id": "k", "type": "kafka", "config": {"partitions": 2, "consumers": 2}},
                               {"id": "w", "type": "distributed_workers", "config": {
                                   "replicas": 1, "workers_per_replica": 2,
                                   "service_time_ms": {"type": "constant", "mean": 50}}}],
                        edges=[{"id": "e1", "source": "c", "target": "api"},
                               {"id": "e2", "source": "api", "target": "k", "type": "message_publish"},
                               {"id": "e3", "source": "k", "target": "w", "type": "message_consume"}])
    r = Simulation(arch, SimulationConfig(duration_s=30, workloads=[{"id": "w", "pattern": {"rps": 100}}])).run()
    lag = r["timeseries"]["components"]["k"]["consumer_lag"]
    assert lag[-1] > 1000  # 100 msg/s in, 40 msg/s out
    assert any("consumer_lag_growing" in b["reasons"] for b in r["bottlenecks"])
    assert r["summary"]["latency_ms"]["p99"] < 100  # producers are not slowed down


def test_gpu_profile_memory_and_fit():
    cat = default_catalog()
    p = build_profile(cat, "llama-3.1-70b", "H100-SXM", 1, 1)
    assert not p.fits and "weights" in p.reason
    p = build_profile(cat, "llama-3.1-8b", "H100-SXM", 1, 1)
    assert p.fits
    assert p.kv_bytes_per_token == 2 * 32 * 8 * 128 * 2
    est = performance_estimate(p, 1000, 200)
    assert est["per_replica_max_tokens_per_s"] > 1000
    assert est["ttft_ms_unloaded"] < 200


def test_gpu_serving_context_length_increases_latency():
    def run(tokens):
        arch = Architecture(nodes=[{"id": "c", "type": "client"},
                                   {"id": "g", "type": "gpu_server", "config": {"model": "llama-3.1-8b",
                                                                                "gpu_count": 1, "tensor_parallel": 1}}],
                            edges=[{"id": "e", "source": "c", "target": "g", "type": "inference"}])
        cfg = SimulationConfig(duration_s=60, warmup_s=10, workloads=[{"id": "w", "pattern": {"rps": 4}, "ai": {
            "input_tokens": {"type": "constant", "mean": tokens}, "output_tokens": {"type": "constant", "mean": 200}}}])
        return Simulation(arch, cfg).run()["components"]["g"]["details"]
    short, long_ = run(500), run(16000)
    assert long_["ttft_ms"]["p50"] > short["ttft_ms"]["p50"] * 5
    assert long_["tpot_ms"]["p50"] > short["tpot_ms"]["p50"]


def test_invalid_graph_rejected():
    arch = Architecture(nodes=[{"id": "c", "type": "client"}, {"id": "db", "type": "postgres"}],
                        edges=[{"id": "e", "source": "c", "target": "db", "type": "http"}])
    rep = validate_architecture(arch)
    assert not rep.valid and rep.errors[0].code == "invalid_edge_type"
    with pytest.raises(SimulationInvalid):
        Simulation(arch)
    cyc = Architecture(nodes=[{"id": "c", "type": "client"}, {"id": "a", "type": "app_server"},
                              {"id": "b", "type": "app_server"}],
                       edges=[{"id": "1", "source": "c", "target": "a"}, {"id": "2", "source": "a", "target": "b"},
                              {"id": "3", "source": "b", "target": "a"}])
    assert any(i.code == "sync_cycle" for i in validate_architecture(cyc).errors)


@pytest.mark.parametrize("name", list(TEMPLATES))
def test_templates_valid_and_simulate(name):
    t = get_template(name)
    sim_cfg = t.pop("simulation", {})
    arch = Architecture(**t)
    assert validate_architecture(arch, for_simulation=True).valid
    cfg = SimulationConfig(**{**sim_cfg, "duration_s": 20, "warmup_s": 2})
    r = Simulation(arch, cfg).run()
    assert r["summary"]["requests"] >= 0
    costs = estimate_costs(arch, r)
    assert costs["hourly_cost"] > 0
    review_architecture(arch)
    generate_experiments(arch, {"duration_s": 20}, r)


def test_economics_formulas():
    arch = Architecture(nodes=[{"id": "g", "type": "gpu_server", "config": {"gpu_count": 8, "hosting": "self_hosted"}}])
    a = EconomicsAssumptions(deployment="self_hosted", pue=1.5, electricity_price_per_kwh=0.1, default_utilisation=1.0,
                             gpu_host_overhead_w_per_gpu=0)
    c = estimate_costs(arch, None, a)
    it_kw = 8 * 700 / 1000
    assert c["energy"]["it_kw"] == pytest.approx(it_kw)
    assert c["energy"]["facility_kw"] == pytest.approx(it_kw * 1.5)
    assert c["energy"]["electricity_cost_per_hour"] == pytest.approx(it_kw * 1.5 * 0.1)
    cloud = estimate_costs(Architecture(nodes=[{"id": "g", "type": "gpu_server"}]), None, EconomicsAssumptions())
    assert cloud["by_category"]["gpu"] == pytest.approx(8 * default_catalog().gpu("H100-SXM")["rental_per_hour"])
    assert cloud["energy"]["electricity_cost_per_hour"] == 0  # included in rental


def test_replications_confidence_interval():
    arch, cfg = single_server(50, 10)
    cfg.duration_s = 30
    out = run_replications(arch, cfg, 4)
    m = out["metrics"]["latency_p50_ms"]
    assert m["low"] <= m["mean"] <= m["high"] and m["n"] == 4


def test_closed_loop_users():
    arch, cfg = single_server(0, 10, workers=4)
    cfg.duration_s = 60
    cfg.workloads[0].mode = "closed"
    cfg.workloads[0].concurrent_users = 20
    from engine.graph.models import Distribution
    cfg.workloads[0].think_time_ms = Distribution.exp(190)
    r = Simulation(arch, cfg).run()
    # interactive response time law: X = N / (R + Z) ~= 20 / (0.01 + 0.19) = 100/s
    assert r["summary"]["throughput_rps"] == pytest.approx(100, rel=0.1)


def test_entry_point_describes_no_incoming():
    from engine.components import registry
    d = registry.get("client").describe()
    assert d["incoming"] == []


def test_simulate_accepts_exported_file():
    import json
    from pathlib import Path
    from engine.core.simulator import simulate
    data = json.loads((Path(__file__).resolve().parents[2] / "examples" / "first_experiment.json").read_text())
    r = simulate(data, {"duration_s": 20, "warmup_s": 2})
    assert r["summary"]["completed"] > 0
    assert r["summary"]["latency_by_workload"].keys() == {"ramp"}  # workload came from the embedded block
