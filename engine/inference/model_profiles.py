"""Analytical LLM serving profiles.

The model is deliberately simple and explicit (no claim of hardware-level
accuracy):

* weights:      params * bytes(precision)
* KV per token: 2 (K,V) * layers * kv_heads * head_dim * bytes(kv dtype)
* prefill:      compute-bound -> 2 * active_params * tokens / (peak_flops * prefill_mfu)
* decode step:  max(memory-bound, compute-bound) where memory traffic is the
                weights plus the KV cache of every active sequence, divided by
                effective HBM bandwidth (peak * decode_efficiency)
* tensor parallel adds a communication overhead per step depending on the
  interconnect (NVLink vs PCIe).

``decode_efficiency`` and ``prefill_mfu`` are calibration factors. Users should
replace them with values fitted to measured benchmarks (e.g. from a real vLLM
run collected by the hybrid execution adapters).
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any

from engine.catalog import Catalog

GB = 1e9


@dataclass
class ServingProfile:
    model: str
    gpu: str
    gpu_count: int
    tensor_parallel: int
    pipeline_parallel: int
    precision: str
    replicas: int
    gpus_per_replica: int
    weight_bytes: float
    kv_bytes_per_token: float
    replica_memory_bytes: float
    kv_capacity_tokens: int
    eff_bandwidth: float  # bytes/s per replica
    eff_flops_prefill: float
    eff_flops_decode: float
    active_params: float
    step_overhead_s: float
    tp_overhead: float
    fits: bool
    reason: str = ""
    context_window: int = 0

    def prefill_s(self, tokens: float) -> float:
        if tokens <= 0:
            return 0.0
        return 2 * self.active_params * tokens / self.eff_flops_prefill * (1 + self.tp_overhead)

    def decode_step_s(self, batch: int, ctx_tokens: float) -> float:
        if batch <= 0:
            return 0.0
        mem = (self.weight_bytes + ctx_tokens * self.kv_bytes_per_token) / self.eff_bandwidth
        compute = 2 * self.active_params * batch / self.eff_flops_decode
        return max(mem, compute) * (1 + self.tp_overhead) + self.step_overhead_s

    def mixed_step_s(self, batch: int, ctx_tokens: float, prefill_tokens: float) -> float:
        """One continuous-batching iteration mixing prefill and decode (chunked-prefill style).

        Memory traffic (weights + KV) and compute (prefill tokens + one token per decoding
        sequence) overlap, so the iteration costs the larger of the two.
        """
        if batch <= 0 and prefill_tokens <= 0:
            return 0.0
        mem = (self.weight_bytes + ctx_tokens * self.kv_bytes_per_token) / self.eff_bandwidth
        compute = (2 * self.active_params * prefill_tokens / self.eff_flops_prefill
                   + 2 * self.active_params * batch / self.eff_flops_decode)
        return max(mem, compute) * (1 + self.tp_overhead) + self.step_overhead_s

    def max_batch_for(self, avg_ctx_tokens: float, max_num_seqs: int) -> int:
        if avg_ctx_tokens <= 0:
            return max_num_seqs
        return max(0, min(max_num_seqs, int(self.kv_capacity_tokens // avg_ctx_tokens)))

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["weight_gb"] = self.weight_bytes / GB
        d["kv_capacity_gb"] = self.kv_capacity_tokens * self.kv_bytes_per_token / GB
        d["kv_mb_per_1k_tokens"] = self.kv_bytes_per_token * 1000 / 1e6
        return d


def build_profile(
    catalog: Catalog,
    model: str,
    gpu: str,
    gpu_count: int,
    tensor_parallel: int = 1,
    pipeline_parallel: int = 1,
    precision: str = "bf16",
    kv_cache_dtype: str = "bf16",
    gpu_memory_utilization: float = 0.9,
    decode_efficiency: float = 0.6,
    prefill_mfu: float = 0.45,
    decode_mfu: float = 0.35,
    step_overhead_ms: float = 2.0,
    activation_reserve_gb: float = 2.0,
) -> ServingProfile:
    g = catalog.gpu(gpu)
    if model not in catalog.self_hosted_models:
        raise KeyError(f"unknown self-hosted model '{model}'. Known: {', '.join(sorted(catalog.self_hosted_models))}")
    m = catalog.self_hosted_models[model]
    pb = catalog.precision_bytes
    if precision not in pb:
        raise KeyError(f"unknown precision '{precision}'")
    per_replica = max(1, tensor_parallel * pipeline_parallel)
    replicas = gpu_count // per_replica
    weight = m["params_b"] * 1e9 * pb[precision]
    kv_tok = 2 * m["layers"] * m["kv_heads"] * m["head_dim"] * pb.get(kv_cache_dtype, 2)
    mem = per_replica * g["memory_gb"] * GB
    usable = mem * gpu_memory_utilization - weight - activation_reserve_gb * GB * per_replica
    kv_cap = int(max(0.0, usable) // kv_tok)
    if precision in ("fp8", "int8"):
        peak = g.get("fp8_tflops", g["bf16_tflops"])
    elif precision == "int4":
        peak = g.get("int4_tops", g["bf16_tflops"])
    else:
        peak = g["bf16_tflops"]
    flops = peak * 1e12 * tensor_parallel
    bw = g["memory_bandwidth_gbps"] * GB * tensor_parallel * decode_efficiency
    nvlink = "nvlink" in g.get("interconnect", "").lower() or "fabric" in g.get("interconnect", "").lower()
    tp_over = (0.04 if nvlink else 0.15) * (tensor_parallel - 1) + 0.03 * (pipeline_parallel - 1)
    fits, reason = True, ""
    if replicas < 1:
        fits, reason = False, f"gpu_count {gpu_count} < tensor_parallel*pipeline_parallel {per_replica}"
    elif gpu_count % per_replica:
        reason = f"{gpu_count % per_replica} GPU(s) unused: gpu_count is not a multiple of tp*pp"
    if weight > mem * gpu_memory_utilization:
        fits = False
        reason = (f"{model} weights need {weight / GB:.1f} GB at {precision} but a replica of {per_replica}x{gpu} "
                  f"offers {mem * gpu_memory_utilization / GB:.1f} GB usable. Increase tensor_parallel or quantise.")
    elif kv_cap < 1024:
        fits = False
        reason = f"only {kv_cap} tokens of KV-cache fit after loading weights; increase memory or parallelism"
    return ServingProfile(
        model=model, gpu=gpu, gpu_count=gpu_count, tensor_parallel=tensor_parallel,
        pipeline_parallel=pipeline_parallel, precision=precision, replicas=max(0, replicas),
        gpus_per_replica=per_replica, weight_bytes=weight, kv_bytes_per_token=kv_tok,
        replica_memory_bytes=mem, kv_capacity_tokens=kv_cap, eff_bandwidth=bw,
        eff_flops_prefill=flops * prefill_mfu, eff_flops_decode=flops * decode_mfu,
        active_params=m["active_params_b"] * 1e9, step_overhead_s=step_overhead_ms / 1000,
        tp_overhead=tp_over, fits=fits, reason=reason, context_window=m.get("context_window", 0),
    )


def performance_estimate(p: ServingProfile, input_tokens: float, output_tokens: float,
                         max_num_seqs: int = 256) -> dict[str, Any]:
    """Steady-state estimates for a homogeneous workload (model-based, not measured)."""
    ctx = input_tokens + output_tokens / 2
    reserve = input_tokens + output_tokens
    bmax = p.max_batch_for(reserve, max_num_seqs)
    curve = []
    for b in sorted({1, 2, 4, 8, 16, 32, 64, 128, 256, 512, bmax}):
        if b < 1 or b > bmax:
            continue
        # steady state: each step also prefills b/output_tokens new sequences on average
        prefill_per_step = b * input_tokens / max(1.0, output_tokens)
        step = p.mixed_step_s(b, b * ctx, prefill_per_step)
        tok_s = b / step
        curve.append({"batch": b, "tpot_ms": step * 1000, "tokens_per_s": tok_s,
                      "requests_per_s": tok_s / max(1.0, output_tokens)})
    best = curve[-1] if curve else None
    return {
        "fits": p.fits,
        "reason": p.reason,
        "ttft_ms_unloaded": p.mixed_step_s(1, input_tokens, input_tokens) * 1000,
        "tpot_ms_unloaded": p.decode_step_s(1, ctx) * 1000,
        "max_batch_by_kv": bmax,
        "per_replica_max_tokens_per_s": best["tokens_per_s"] if best else 0.0,
        "per_replica_max_requests_per_s": best["requests_per_s"] if best else 0.0,
        "cluster_max_requests_per_s": (best["requests_per_s"] if best else 0.0) * p.replicas,
        "batch_curve": curve,
        "basis": "analytical roofline estimate (uncalibrated unless calibration factors were fitted)",
    }


def capacity_plan(catalog: Catalog, model: str, gpu: str, target_rps: float, input_tokens: float,
                  output_tokens: float, tensor_parallel: int, precision: str = "bf16",
                  target_utilisation: float = 0.7, max_num_seqs: int = 256, **kw: Any) -> dict[str, Any]:
    pp = int(kw.pop("pipeline_parallel", 1) or 1)
    one = build_profile(catalog, model, gpu, tensor_parallel * pp, tensor_parallel=tensor_parallel,
                        pipeline_parallel=pp, precision=precision, **kw)
    est = performance_estimate(one, input_tokens, output_tokens, max_num_seqs)
    per = est["per_replica_max_requests_per_s"] * target_utilisation
    replicas = math.ceil(target_rps / per) if per > 0 else None
    gpus = replicas * one.gpus_per_replica if replicas else None
    return {
        "model": model, "gpu": gpu, "precision": precision, "tensor_parallel": tensor_parallel,
        "fits": one.fits, "reason": one.reason,
        "replicas_required": replicas, "gpus_required": gpus,
        "per_replica_sustainable_rps": per,
        "gpu_hourly_cost": (gpus or 0) * catalog.gpu(gpu).get("rental_per_hour", 0),
        "estimate": est,
        "basis": est["basis"],
    }
