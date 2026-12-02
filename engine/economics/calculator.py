"""Data-centre and cloud economics.

Independent of the simulator: it consumes an architecture, optional simulation
results (for utilisation, token usage and request counts) and pricing
assumptions, and produces a cost/energy breakdown.

Core formulas:
    E_facility       = E_IT x PUE
    C_electricity    = E_facility(kWh) x tariff
    C_GPU            = GPU_count x hourly_GPU_price x hours
    C_request        = total_cost / successful_requests
    C_per_M_tokens   = total_cost x 1e6 / generated_tokens

Electricity is charged only where the operator pays for power (self-hosted /
colocation / owned); for cloud rental it is included in the instance price and
reported for information (energy, carbon) only.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Literal

from pydantic import BaseModel, Field

from engine.catalog import Catalog, default_catalog
from engine.components import registry
from engine.graph.models import Architecture
from engine.graph.traversal import resolve_regions

HOURS_PER_MONTH = 730.0


class EconomicsAssumptions(BaseModel):
    default_region: str = "us-east"
    deployment: Literal["cloud", "self_hosted"] = "cloud"
    electricity_price_per_kwh: float | None = Field(None, ge=0)
    pue: float | None = Field(None, ge=1)
    amortization_months: int = Field(36, ge=1)
    server_overhead_fraction: float = Field(0.25, ge=0, description="Chassis/CPU/RAM/NIC cost as a fraction of GPU capex")
    maintenance_fraction_per_year: float = Field(0.08, ge=0)
    reserved_discount: float = Field(0.0, ge=0, le=0.9, description="Discount for committed/reserved capacity")
    software_licensing_per_month: float = Field(0.0, ge=0)
    ops_staff_per_month: float = Field(0.0, ge=0)
    gpu_idle_power_fraction: float = Field(0.25, ge=0, le=1)
    cpu_idle_power_fraction: float = Field(0.4, ge=0, le=1)
    gpu_host_overhead_w_per_gpu: float = Field(250, ge=0, description="CPU/RAM/fans/NIC power per GPU")
    default_utilisation: float = Field(0.5, ge=0, le=1, description="Used when no simulation result is supplied")
    cpu_server_capex_per_vcpu: float = Field(250, ge=0)


class CostLine(BaseModel):
    component_id: str | None
    name: str
    category: str
    hourly: float
    basis: str
    usage_based: bool = False


def _util(result: dict | None, cid: str, default: float) -> float:
    if not result:
        return default
    c = result.get("components", {}).get(cid)
    return c["utilisation_avg"] if c else default


def estimate_costs(arch: Architecture, result: dict[str, Any] | None = None,
                   assumptions: EconomicsAssumptions | None = None,
                   catalog: Catalog | None = None) -> dict[str, Any]:
    a = assumptions or EconomicsAssumptions()
    cat = catalog or default_catalog()
    regions = resolve_regions(arch)
    lines: list[CostLine] = []
    power_w: dict[str, float] = defaultdict(float)  # by region
    gpu_count_total = 0.0
    duration = result["run"]["duration_s"] if result else 3600.0
    counters = (result or {}).get("summary", {}).get("counters", {})
    managed = cat.managed
    disc = 1 - a.reserved_discount
    amort_h = a.amortization_months * HOURS_PER_MONTH
    region_overrides: dict[str, dict] = {}
    equipment: dict[str, list] = defaultdict(list)
    renewables: dict[str, Any] = {}

    def region_of(cid: str) -> str:
        return regions.get(cid) or a.default_region

    def mult(cid: str) -> float:
        return cat.regions.get(region_of(cid), {}).get("price_multiplier", 1.0)

    def add(cid, name, category, hourly, basis, usage=False):
        if hourly:
            lines.append(CostLine(component_id=cid, name=name, category=category, hourly=hourly, basis=basis,
                                  usage_based=usage))

    def instance(cid, name, itype, count, util, category="compute"):
        spec = cat.instances.get(itype)
        if not spec or count <= 0:
            return
        if a.deployment == "cloud":
            add(cid, name, category, spec["price_per_hour"] * count * mult(cid) * disc,
                f"{count:g} x {itype} @ ${spec['price_per_hour']}/h x region {mult(cid):g}")
        else:
            capex = spec["vcpu"] * a.cpu_server_capex_per_vcpu * count
            add(cid, name, category, capex / amort_h, f"{count:g} x {itype} capex amortised over {a.amortization_months} mo")
            add(cid, name + " maintenance", "operations", capex * a.maintenance_fraction_per_year / 8760,
                f"{a.maintenance_fraction_per_year:.0%}/yr of capex")
        p = spec.get("power_w", 100)
        power_w[region_of(cid)] += count * p * (a.cpu_idle_power_fraction + (1 - a.cpu_idle_power_fraction) * util)

    def gpus(cid, name, gpu_model, count, util, hosting):
        nonlocal gpu_count_total
        g = cat.gpus.get(gpu_model)
        if not g or count <= 0:
            return
        gpu_count_total += count
        if (hosting == "cloud_rental" and a.deployment == "cloud") or not g.get("acquisition_price"):
            note = "" if g.get("acquisition_price") or hosting == "cloud_rental" else " (cloud-only; not sold)"
            add(cid, name, "gpu", g["rental_per_hour"] * count * mult(cid) * disc,
                f"{count} x {gpu_model} @ ${g['rental_per_hour']}/GPU-h{note}")
        else:
            capex = g["acquisition_price"] * count * (1 + a.server_overhead_fraction)
            add(cid, name, "gpu", capex / amort_h,
                f"{count} x {gpu_model} @ ${g['acquisition_price']:,} (+{a.server_overhead_fraction:.0%} server) / "
                f"{a.amortization_months} mo")
            add(cid, name + " maintenance", "operations", capex * a.maintenance_fraction_per_year / 8760,
                f"{a.maintenance_fraction_per_year:.0%}/yr of capex")
        power_w[region_of(cid)] += count * (g["tdp_w"] * (a.gpu_idle_power_fraction + (1 - a.gpu_idle_power_fraction) * util)
                                            + a.gpu_host_overhead_w_per_gpu)

    for n in arch.nodes:
        if not registry.has(n.type):
            continue
        cls = registry.get(n.type)
        cfg = cls.parse_config(n.config)
        cid, name = n.id, n.name or n.id
        t = cls.kind()  # variants are priced like the core model they derive from
        u = _util(result, cid, a.default_utilisation)
        comp_res = (result or {}).get("components", {}).get(cid, {})
        details = comp_res.get("details", {})
        if t == "client":
            continue
        if t in ("gpu_server", "inference_server", "gpu_instance"):
            gpus(cid, name, cfg.gpu_model, cfg.gpu_count, u, cfg.hosting)
        elif t in ("llm", "multimodal_llm", "embedding_model"):
            model = cfg.model
            prof = cat.hosted_models.get(model)
            if prof is not None:
                pin = getattr(cfg, "input_price_per_m", None) or prof.get("input_price_per_m", 0)
                pout = getattr(cfg, "output_price_per_m", None) or prof.get("output_price_per_m", 0)
                tin = counters.get(f"hosted_in:{model}", 0)
                tout = counters.get(f"hosted_out:{model}", 0)
                period = (tin * pin + tout * pout) / 1e6
                add(cid, name + f" tokens ({model})", "ai_api", period * 3600 / duration,
                    f"{tin:,} in x ${pin}/M + {tout:,} out x ${pout}/M over {duration:g}s", usage=True)
            if t == "embedding_model" and cfg.gpu_model and cfg.gpus_per_replica:
                gpus(cid, name, cfg.gpu_model, cfg.gpus_per_replica * cfg.replicas, u, "cloud_rental")
        elif t == "media_model":
            if cfg.gpu_model and cfg.gpus_per_replica:
                gpus(cid, name, cfg.gpu_model, cfg.gpus_per_replica * cfg.replicas, u, "cloud_rental")
            else:
                instance(cid, name, cfg.instance_type, cfg.replicas, u)
        elif t == "external_api":
            calls = comp_res.get("details", {}).get("billable_calls", 0)
            if cfg.price_per_1k_calls and calls:
                add(cid, name + f" ({cfg.provider})", "third_party", calls / 1000 * cfg.price_per_1k_calls * 3600 / duration,
                    f"{calls:,} calls x ${cfg.price_per_1k_calls}/1k over {duration:g}s", usage=True)
        elif t == "human_review":
            reviews = details.get("reviews", 0)
            if reviews:
                add(cid, name, "operations", reviews * cfg.cost_per_review * 3600 / duration,
                    f"{reviews:,} reviews x ${cfg.cost_per_review} over {duration:g}s", usage=True)
        elif t == "semantic_cache":
            instance(cid, name, cfg.instance_type, cfg.replicas, u)
        elif t == "scheduled_job":
            instance(cid, name, cfg.instance_type, cfg.replicas, u)
        elif t in ("transformer", "generator"):
            add(cid, name, "facilities", cfg.price / amort_h, f"capex ${cfg.price:,} / {a.amortization_months} mo")
            if t == "transformer":
                equipment["transformer"].append(cfg)
            elif cfg.standby_cost_per_month:
                add(cid, name + " standby", "operations", cfg.standby_cost_per_month / HOURS_PER_MONTH,
                    "fuel, testing and maintenance")
        elif t == "battery_storage":
            capex = cfg.capacity_kwh * cfg.price_per_kwh
            add(cid, name, "facilities", capex / amort_h, f"{cfg.capacity_kwh:,.0f} kWh x ${cfg.price_per_kwh}/kWh / "
                f"{a.amortization_months} mo")
        elif t == "renewable_supply":
            renewables[region_of(cid)] = cfg
        elif t == "postgres":
            instance(cid, name, cfg.instance_type, 1 + cfg.read_replicas, u)
            add(cid, name + " storage", "storage",
                cfg.storage_gb * (1 + cfg.read_replicas) * managed.get("block_storage_gb_month", 0.10) / HOURS_PER_MONTH,
                f"{cfg.storage_gb:g} GB x {1 + cfg.read_replicas} instance(s)")
        elif t == "redis":
            instance(cid, name, cfg.instance_type, cfg.replicas, u)
        elif t in ("kafka", "rabbitmq"):
            instance(cid, name, cfg.instance_type, cfg.brokers, u)
        elif t == "load_balancer":
            instance(cid, name, cfg.instance_type, cfg.replicas, u, "networking")
        elif t == "vector_db":
            instance(cid, name, cfg.instance_type, cfg.replicas, u)
        elif t == "object_storage":
            add(cid, name, "storage", cfg.stored_tb * 1024 * managed["object_storage_gb_month"] / HOURS_PER_MONTH,
                f"{cfg.stored_tb:g} TB @ ${managed['object_storage_gb_month']}/GB-mo")
        elif t == "cdn":
            egress_gb = comp_res.get("counters", {}).get("egress_kb", 0) / 1024 / 1024
            add(cid, name + " egress", "networking", egress_gb * managed["egress_gb"] * 3600 / duration,
                f"{egress_gb:.2f} GB egress over {duration:g}s", usage=True)
        elif t == "serverless_function":
            gbs = details.get("gb_seconds", 0.0)
            reqs = comp_res.get("completed", 0)
            period = gbs * managed["serverless_gb_second"] + reqs / 1e6 * managed["serverless_per_million_requests"]
            add(cid, name, "compute", period * 3600 / duration, f"{gbs:.0f} GB-s, {reqs:,} invocations", usage=True)
        elif t == "kubernetes_cluster":
            add(cid, name + " control plane", "compute", cfg.control_plane_per_hour, "managed control plane")
        elif t in ("server_rack", "gpu_rack", "storage_rack", "network_rack"):
            add(cid, name, "facilities", cfg.monthly_cost / HOURS_PER_MONTH, "colocation commitment")
            equipment["racks"].append((cid, cfg))
        elif t in ("pdu", "ups", "cooling_system"):
            add(cid, name, "facilities", cfg.price / amort_h, f"capex ${cfg.price:,} / {a.amortization_months} mo")
            equipment[t].append(cfg)
        elif t in ("infiniband", "network_interface"):
            add(cid, name, "networking", cfg.price / amort_h, f"capex ${cfg.price:,} / {a.amortization_months} mo")
            power_w[region_of(cid)] += cfg.power_w
        elif t == "training_workload":
            hours_frac = cfg.hours_per_day / 24
            g = cat.gpus.get(cfg.gpu_model)
            if g:
                gpus(cid, name, cfg.gpu_model, cfg.gpu_count * hours_frac, cfg.utilisation, cfg.hosting)
        elif t == "datacenter_region":
            region_overrides[cfg.region] = {"pue": cfg.pue, "price": cfg.electricity_price_per_kwh,
                                            "deployment": cfg.deployment}
        elif hasattr(cfg, "instance_type") and hasattr(cfg, "replicas"):
            reps = details.get("replica_seconds", 0) / duration if details.get("replica_seconds") else cfg.replicas
            instance(cid, name, cfg.instance_type, reps, u)

    # inter-region data transfer
    if result:
        for e in arch.edges:
            rs, rt = regions.get(e.source), regions.get(e.target)
            if rs and rt and rs != rt:
                kb = result.get("edges", {}).get(e.id, {}).get("kb", 0)
                gb = kb / 1024 / 1024
                add(None, f"Inter-region transfer {e.source}->{e.target}", "networking",
                    gb * managed["inter_region_gb"] * 3600 / duration, f"{gb:.3f} GB", usage=True)

    # derived PUE from explicit facility equipment
    derived_pue = None
    if equipment.get("cooling_system") or equipment.get("ups") or equipment.get("pdu") or equipment.get("transformer"):
        cop = min((c.cop for c in equipment.get("cooling_system", [])), default=None)
        ups_eff = min((c.efficiency for c in equipment.get("ups", [])), default=1.0)
        pdu_eff = min((c.efficiency for c in equipment.get("pdu", [])), default=1.0)
        derived_pue = 1 + (1 / cop if cop else 0.35) + (1 / ups_eff - 1) + (1 / pdu_eff - 1) + 0.03
        # transformers sit in series with UPS/PDU: their losses add
        derived_pue += sum(1 / c.efficiency - 1 for c in equipment.get("transformer", []))

    energy = {}
    elec_hourly = 0.0
    it_kw_total = fac_kw_total = carbon_kg_h = 0.0
    for region, w in power_w.items():
        rc = cat.regions.get(region, {})
        ov = region_overrides.get(region, {})
        pue = a.pue or ov.get("pue") or derived_pue or rc.get("pue", 1.4)
        tariff = a.electricity_price_per_kwh if a.electricity_price_per_kwh is not None else (
            ov.get("price") if ov.get("price") is not None else rc.get("electricity_price_per_kwh", 0.12))
        it_kw = w / 1000
        fac_kw = it_kw * pue
        grid_carbon = rc.get("carbon_g_per_kwh", 400)
        ren = renewables.get(region)
        if ren is not None:  # blend renewable supply into price and carbon intensity
            tariff = ren.share_of_energy * ren.price_per_kwh + (1 - ren.share_of_energy) * tariff
            grid_carbon = ren.share_of_energy * ren.carbon_g_per_kwh + (1 - ren.share_of_energy) * grid_carbon
        charged = a.deployment == "self_hosted" or ov.get("deployment") in ("colocation", "owned")
        cost_h = fac_kw * tariff if charged else 0.0
        elec_hourly += cost_h
        it_kw_total += it_kw
        fac_kw_total += fac_kw
        carbon_kg_h += fac_kw * grid_carbon / 1000
        energy[region] = {"it_kw": it_kw, "pue": pue, "facility_kw": fac_kw, "tariff_per_kwh": tariff,
                          "electricity_cost_per_hour": cost_h, "charged": charged,
                          "kwh_per_month": fac_kw * HOURS_PER_MONTH}
        if cost_h:
            add(None, f"Electricity ({region}, PUE {pue:.2f})", "facilities", cost_h,
                f"{it_kw:.1f} kW IT x PUE {pue:.2f} x ${tariff}/kWh")

    if a.software_licensing_per_month:
        add(None, "Software & licensing", "operations", a.software_licensing_per_month / HOURS_PER_MONTH, "assumption")
    if a.ops_staff_per_month:
        add(None, "Operations staff", "operations", a.ops_staff_per_month / HOURS_PER_MONTH, "assumption")

    hourly = sum(l.hourly for l in lines)
    by_cat: dict[str, float] = defaultdict(float)
    for l in lines:
        by_cat[l.category] += l.hourly
    summary = (result or {}).get("summary", {})
    thr = summary.get("throughput_rps", 0.0)
    out_tokens_h = counters.get("output_tokens", 0) / duration * 3600 if result else 0.0
    all_tokens_h = (counters.get("output_tokens", 0) + counters.get("input_tokens", 0)) / duration * 3600 if result else 0
    wf_h = counters.get("workflows_completed", 0) / duration * 3600 if result else 0.0
    wf_fail = counters.get("workflows_failed", 0)
    unit = {
        "cost_per_request": hourly / (thr * 3600) if thr else None,
        "cost_per_million_successful_requests": hourly / (thr * 3600) * 1e6 if thr else None,
        "cost_per_million_generated_tokens": hourly / out_tokens_h * 1e6 if out_tokens_h else None,
        "cost_per_million_processed_tokens": hourly / all_tokens_h * 1e6 if all_tokens_h else None,
        "cost_per_completed_workflow": hourly / wf_h if wf_h else None,
        "failed_workflow_share": wf_fail / (wf_fail + counters.get("workflows_completed", 0))
        if (wf_fail + counters.get("workflows_completed", 0)) else 0.0,
        "error_rate": summary.get("error_rate", 0.0),
    }
    return {
        "currency": "USD",
        "assumptions": a.model_dump(),
        "catalog_versions": cat.versions(),
        "hourly_cost": hourly,
        "monthly_cost": hourly * HOURS_PER_MONTH,
        "by_category": dict(by_cat),
        "lines": [l.model_dump() for l in sorted(lines, key=lambda l: -l.hourly)],
        "energy": {
            "regions": energy,
            "it_kw": it_kw_total,
            "facility_kw": fac_kw_total,
            "kwh_per_month": fac_kw_total * HOURS_PER_MONTH,
            "electricity_cost_per_hour": elec_hourly,
            "electricity_cost_per_month": elec_hourly * HOURS_PER_MONTH,
            "carbon_kg_per_hour": carbon_kg_h,
            "derived_pue_from_equipment": derived_pue,
        },
        "gpu": {"gpus": gpu_count_total, "gpu_hours_per_hour": gpu_count_total,
                "gpu_hours_per_month": gpu_count_total * HOURS_PER_MONTH},
        "unit_economics": unit,
        "basis": ("Model-based estimate from catalogue prices and simulated utilisation/usage"
                  if result else "Static estimate without simulation (default utilisation, no usage-based costs)"),
    }
