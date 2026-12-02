"""Behavioural tests for the extended component catalogue."""
import pytest

from engine.components import registry
from engine.core.simulator import simulate
from engine.economics.calculator import EconomicsAssumptions, estimate_costs
from engine.graph.models import Architecture
from engine.graph.validator import validate_architecture


def _wl(rps, **ai):
    w = {"id": "w", "pattern": {"rps": rps}}
    if ai:
        w["ai"] = {k: {"type": "constant", "mean": v} for k, v in ai.items()}
    return w


def _run(nodes, edges, duration=60, workloads=None, **kw):
    cfg = {"duration_s": duration, "warmup_s": 5, "seed": 3, "workloads": workloads or [_wl(50)], **kw}
    return simulate({"nodes": nodes, "edges": edges}, cfg)


def test_catalogue_is_complete_and_well_formed():
    types = registry.all_types()
    assert len(types) >= 130
    for t, cls in types.items():
        d = cls.describe()
        assert d["group"], f"{t} has no palette group"
        assert d["label"] and d["description"]
        assert registry.kind_of(t) in types
    # the spec's component list, plus modern AI-serving and data-centre additions
    for t in ("semantic_cache", "rate_limiter", "mcp_server", "code_sandbox", "speech_to_text", "image_generation",
              "batch_inference_job", "document_ingestion", "tpu_pod", "trainium_instance", "gb200_nvl72",
              "data_warehouse", "connection_pooler", "stream_processor", "liquid_cooling", "renewable_supply"):
        assert t in types


def test_every_accelerator_variant_serves_its_default_model():
    for t, cls in registry.all_types().items():
        if cls.kind() != "gpu_server":
            continue
        r = _run([{"id": "c", "type": "client"}, {"id": "g", "type": t}],
                 [{"id": "e", "source": "c", "target": "g", "type": "inference"}], duration=15,
                 workloads=[_wl(1, input_tokens=500, output_tokens=50)])
        assert r["summary"]["completed"] > 0, t


def test_rate_limiter_caps_admitted_rate():
    r = _run([{"id": "c", "type": "client"},
              {"id": "rl", "type": "rate_limiter", "config": {"rate_per_s": 100, "burst": 20}},
              {"id": "s", "type": "app_server", "config": {"replicas": 10}}],
             [{"id": "e1", "source": "c", "target": "rl"}, {"id": "e2", "source": "rl", "target": "s"}],
             workloads=[_wl(300)])
    s = r["summary"]
    assert s["throughput_rps"] == pytest.approx(100, rel=0.1)
    assert s["failure_kinds"].get("rate_limited", 0) > 0


def test_semantic_cache_saves_tokens_in_proportion_to_hit_ratio():
    def tokens(hit):
        r = _run([{"id": "c", "type": "client"}, {"id": "sc", "type": "semantic_cache",
                                                    "config": {"hit_ratio": hit, "warmup_s": 0}},
                  {"id": "llm", "type": "llm", "config": {"model": "hosted-small"}}],
                 [{"id": "e1", "source": "c", "target": "sc", "type": "inference"},
                  {"id": "e2", "source": "sc", "target": "llm", "type": "inference"}],
                 workloads=[_wl(20, input_tokens=1000, output_tokens=100)])
        return r["components"]["llm"]["completed"], r

    base, _ = tokens(0.0)
    cached, r = tokens(0.6)
    assert cached / base == pytest.approx(0.4, abs=0.06)
    assert r["components"]["sc"]["details"]["hits"] > 0 if "hits" in r["components"]["sc"].get("details", {}) else True


def test_llm_backed_by_accelerator_variant_is_self_hosted():
    nodes = [{"id": "c", "type": "client"}, {"id": "llm", "type": "llm", "config": {"model": "llama-3.1-70b"}},
             {"id": "tpu", "type": "tpu_pod"}]
    edges = [{"id": "e1", "source": "c", "target": "llm", "type": "inference"},
             {"id": "e2", "source": "llm", "target": "tpu", "type": "inference"}]
    arch = Architecture(nodes=nodes, edges=edges)
    assert not validate_architecture(arch, for_simulation=True).errors
    r = _run(nodes, edges, duration=20, workloads=[_wl(1, input_tokens=500, output_tokens=50)])
    assert r["components"]["tpu"]["completed"] > 0
    costs = estimate_costs(arch, r)
    assert not [l for l in costs["lines"] if l["category"] == "ai_api"], "TPU-backed LLM must not be billed as hosted"


def test_scheduled_batch_inference_competes_with_online_traffic():
    def online_p50(with_batch):
        nodes = [{"id": "c", "type": "client"},
                 {"id": "g", "type": "gpu_server", "config": {"model": "llama-3.1-8b", "gpu_model": "L40S",
                                                              "gpu_count": 1, "tensor_parallel": 1}}]
        edges = [{"id": "e1", "source": "c", "target": "g", "type": "inference"}]
        if with_batch:
            nodes.append({"id": "job", "type": "batch_inference_job",
                          "config": {"interval_s": 30, "start_offset_s": 5, "items_per_run": {"type": "constant", "mean": 400},
                                     "parallelism": 64}})
            edges.append({"id": "e2", "source": "job", "target": "g", "type": "inference"})
        r = _run(nodes, edges, workloads=[_wl(1, input_tokens=800, output_tokens=100)])
        return r["summary"]["latency_by_workload"]["w"]["p50"], r
    alone, _ = online_p50(False)
    shared, r = online_p50(True)
    assert shared > alone * 1.5
    job = r["components"]["job"]
    # 400 items do not finish within the 30 s interval on one L40S: the job overruns its schedule
    assert job["completed"] > 0 and job["details"]["overruns"] >= 1


def test_jobs_only_architecture_is_valid_and_runs():
    nodes = [{"id": "etl", "type": "etl_pipeline", "config": {"interval_s": 20, "items_per_run": {"type": "constant", "mean": 50}}},
             {"id": "wh", "type": "data_warehouse"}]
    edges = [{"id": "e", "source": "etl", "target": "wh", "type": "database_query"}]
    rep = validate_architecture(Architecture(nodes=nodes, edges=edges), for_simulation=True)
    assert not rep.errors and not [w for w in rep.warnings if w["code"] == "unreachable"]
    r = _run(nodes, edges, workloads=[])
    assert r["components"]["wh"]["completed"] >= 100


def test_external_api_rate_limit_and_usage_cost():
    nodes = [{"id": "c", "type": "client"}, {"id": "s", "type": "app_server"},
             {"id": "mail", "type": "email_service", "config": {"rate_limit_per_s": 10}}]
    edges = [{"id": "e1", "source": "c", "target": "s"}, {"id": "e2", "source": "s", "target": "mail"}]
    r = _run(nodes, edges, workloads=[_wl(30)])
    assert r["summary"]["failure_kinds"].get("rate_limited", 0) > 0
    costs = estimate_costs(Architecture(nodes=nodes, edges=edges), r)
    assert any(l["category"] == "third_party" for l in costs["lines"])


def test_human_review_delays_only_the_sampled_share():
    nodes = [{"id": "c", "type": "client"},
             {"id": "hr", "type": "human_review", "config": {"review_fraction": 0.1, "reviewers": 50,
                                                             "rejection_rate": 0.0,
                                                             "review_time_s": {"type": "constant", "mean": 60}}},
             {"id": "s", "type": "app_server"}]
    edges = [{"id": "e1", "source": "c", "target": "hr"}, {"id": "e2", "source": "hr", "target": "s"}]
    lat = _run(nodes, edges, duration=300, workloads=[_wl(5)])["summary"]["latency_ms"]
    assert lat["p50"] < 100 and lat["p99"] >= 60_000


def test_prefix_cache_and_speculative_decoding_improve_serving():
    def run(extra):
        nodes = [{"id": "c", "type": "client"},
                 {"id": "g", "type": "gpu_server", "config": {"model": "llama-3.1-8b", "gpu_model": "H100-SXM",
                                                              "gpu_count": 1, "tensor_parallel": 1, **extra}}]
        r = _run(nodes, [{"id": "e", "source": "c", "target": "g", "type": "inference"}],
                 workloads=[_wl(4, input_tokens=3000, output_tokens=300)])
        return r["components"]["g"]["details"]
    base = run({})
    prefix = run({"prefix_cache_hit_ratio": 0.8})
    spec = run({"speculative_decoding": {"enabled": True, "mean_accepted_tokens": 3}})
    assert prefix["ttft_ms"]["p50"] < base["ttft_ms"]["p50"] * 0.5
    assert spec["tpot_ms"]["p50"] < base["tpot_ms"]["p50"] * 0.8


def test_facility_equipment_and_renewables_in_economics():
    base_nodes = [{"id": "g", "type": "gpu_server", "config": {"hosting": "self_hosted"}},
                  {"id": "cool", "type": "liquid_cooling"}]
    a = EconomicsAssumptions(deployment="self_hosted")
    plain = estimate_costs(Architecture(nodes=base_nodes, edges=[]), None, a)
    with_tx = estimate_costs(Architecture(nodes=base_nodes + [{"id": "tx", "type": "transformer"}], edges=[]), None, a)
    assert with_tx["energy"]["derived_pue_from_equipment"] > plain["energy"]["derived_pue_from_equipment"]
    green = estimate_costs(Architecture(nodes=base_nodes + [{"id": "ppa", "type": "renewable_supply",
                                                             "config": {"share_of_energy": 0.8}}], edges=[]), None, a)
    assert green["energy"]["carbon_kg_per_hour"] < plain["energy"]["carbon_kg_per_hour"] * 0.4
    # cloud-only accelerators fall back to rental pricing even when self-hosting is requested
    tpu = estimate_costs(Architecture(nodes=[{"id": "t", "type": "tpu_pod", "config": {"hosting": "self_hosted"}}],
                                      edges=[]), None, a)
    assert any("not sold" in l["basis"] for l in tpu["lines"])


def test_spot_pool_defaults_to_preemptions():
    cls = registry.get("spot_instance_pool")
    assert cls.default_behaviour["failure_rate_per_hour"] > 0
    assert registry.kind_of("spot_instance_pool") == "app_server"


def test_k6_export_follows_the_simulated_arrival_process():
    from engine.graph.models import WorkloadSource
    from engine.workloads.k6 import to_k6
    script = to_k6(WorkloadSource(id="ramp", pattern={"type": "ramp", "rps": 100, "peak_rps": 1600}),
                   "http://localhost:8080/", 60, step_s=10)
    assert "ramping-arrival-rate" in script and '"target": 1600' in script
    closed = to_k6(WorkloadSource(id="u", mode="closed", concurrent_users=50), "http://x/", 30)
    assert "constant-vus" in closed and '"vus": 50' in closed
