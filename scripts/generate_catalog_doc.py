"""Generate docs/COMPONENT_CATALOG.md from the plugin registry (run via `make examples`)."""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from engine.catalog import default_catalog
from engine.components import registry

ROOT = Path(__file__).resolve().parents[1]
BEHAVIOUR = {
    "app_server": "worker pool + queue", "load_balancer": "load balancing", "postgres": "database (connections, "
    "replicas, contention)", "redis": "cache (hit ratio)", "kafka": "log / queue (partitions, consumer lag)",
    "rabbitmq": "broker queue", "gpu_server": "continuous-batching GPU serving", "llm": "LLM (hosted or self-hosted)",
    "serverless_function": "serverless (cold starts)", "object_storage": "object storage", "cdn": "CDN (edge hits)",
    "vector_db": "vector search", "training_workload": "GPU-hours (economics)", "scheduled_job": "self-triggering batch",
    "external_api": "third-party (rate limits, per-call price)", "media_model": "payload-scaled inference",
    "cooling_system": "cooling (COP → PUE)", "infiniband": "fabric (capex, power)",
}


def main() -> None:
    cats = registry.CATEGORIES
    by: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    for t, cls in registry.all_types().items():
        by[cls.category][cls.group or "Other"].append(cls)
    total = len(registry.all_types())
    cat = default_catalog()
    out = ["# Component catalogue", "",
           f"ArchSim AI ships **{total} component types** in {len(cats)} categories. Every type is a plugin with a typed, "
           "versioned configuration schema (rendered as a form in the Studio), allowed connection types, a simulation "
           "behaviour, failure characteristics and economics. Variants reuse a core behaviour model with defaults "
           "tuned to the product; the *Behaves as* column names that model.", "",
           "> Defaults are planning reference points, not vendor benchmarks. Tune them, or replace them with "
           "measurements from the real-execution adapters.", "",
           "_Generated from the plugin registry by `scripts/generate_catalog_doc.py`; do not edit by hand._", "",
           "| Category | Types |", "|---|---|"]
    for c, title in cats.items():
        out.append(f"| [{title}](#{title.lower().replace(' ', '-')}) | {sum(len(v) for v in by[c].values())} |")
    for c, title in cats.items():
        out += ["", f"## {title}", ""]
        for group, items in by[c].items():
            out += [f"### {group}", "", "| Component | Type | Behaves as | Accepts | Description |", "|---|---|---|---|---|"]
            for cls in sorted(items, key=lambda k: k.label):
                kind = cls.kind()
                behaves = "—" if kind == cls.type else f"`{kind}`"
                if kind == cls.type and kind in BEHAVIOUR:
                    behaves = BEHAVIOUR[kind]
                acc = ", ".join(sorted(cls.incoming)) if cls.incoming else ("entry point" if cls.incoming == set()
                                                                            else "any request edge")
                if cls.is_source:
                    acc = "traffic source"
                if not cls.request_path:
                    acc = "structural (group / economics)"
                out.append(f"| **{cls.label}** | `{cls.type}` | {behaves} | {acc} | {cls.description} |")
            out.append("")
    gpus = cat.gpus
    out += ["## Accelerator catalogue", "",
            f"Version `{cat.versions().get('gpus', '')}`. Dense peak figures from vendor datasheets; prices are "
            "illustrative and overridable per project.", "",
            "| Accelerator | Vendor | Memory (GB) | Bandwidth (GB/s) | BF16 TFLOPS | FP8 TFLOPS | TDP (W) | $/GPU-h |",
            "|---|---|---|---|---|---|---|---|"]
    for k, g in gpus.items():
        out.append(f"| {k} | {g['manufacturer']} | {g['memory_gb']} | {g['memory_bandwidth_gbps']:,} | "
                   f"{g['bf16_tflops']:,} | {g['fp8_tflops']:,} | {g['tdp_w']} | {g['rental_per_hour']} |")
    models = json.loads((ROOT / "data/llm_profiles/models.json").read_text())
    out += ["", "## Model catalogue", "", "| Model | Params (B) | Active (B) | Layers | Context | Notes |",
            "|---|---|---|---|---|---|"]
    for k, m in models["self_hosted"].items():
        moe = "MoE" if m["active_params_b"] < m["params_b"] else "dense"
        out.append(f"| `{k}` | {m['params_b']} | {m['active_params_b']} | {m['layers']} | {m['context_window']:,} | "
                   f"{moe}; {m['source']} |")
    for k, m in models["hosted"].items():
        if "input_price_per_m" in m:
            out.append(f"| `{k}` (hosted API) | — | — | — | {m.get('context_window', 0):,} | "
                       f"${m['input_price_per_m']}/M in, ${m['output_price_per_m']}/M out |")
    (ROOT / "docs/COMPONENT_CATALOG.md").write_text("\n".join(out) + "\n")
    print(f"wrote docs/COMPONENT_CATALOG.md ({total} components, {len(gpus)} accelerators)")


if __name__ == "__main__":
    main()
