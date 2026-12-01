from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.architectures.service import parse_graph
from app.auth.deps import current_user, require_architecture, require_simulation
from app.database.models import (
    ArchitectureVersion, CloudPricing, EnergyPricing, HardwareCatalogRow, Project, SimulationResult, User,
)
from app.database.session import get_db
from engine.catalog import default_catalog
from engine.economics.calculator import EconomicsAssumptions, estimate_costs
from engine.inference.model_profiles import build_profile, capacity_plan, performance_estimate

router = APIRouter(prefix="/economics", tags=["economics"])


def seed_pricing(db: Session) -> None:
    """Load versioned catalogues into the pricing tables (idempotent per version)."""
    cat = default_catalog()
    ver = cat.gpus_doc["version"]
    if db.query(HardwareCatalogRow).filter_by(version=ver).count():
        return
    for name, g in cat.gpus.items():
        db.add(HardwareCatalogRow(manufacturer=g["manufacturer"], model=name, hardware_type="gpu",
                                  specifications_json={k: v for k, v in g.items()
                                                       if k not in ("rental_per_hour", "acquisition_price")},
                                  pricing_json={"rental_per_hour": g["rental_per_hour"],
                                                "acquisition_price": g["acquisition_price"]},
                                  source=g.get("source", ""), version=ver))
    eff = cat.pricing_doc.get("effective_date", "")
    for region, r in cat.regions.items():
        for itype, spec in cat.instances.items():
            db.add(CloudPricing(provider="generic", region=region, instance_type=itype,
                                price_per_hour=round(spec["price_per_hour"] * r["price_multiplier"], 5),
                                effective_date=eff, source=f"catalog {cat.pricing_doc['version']}"))
        db.add(EnergyPricing(region=region, electricity_price_per_kwh=r["electricity_price_per_kwh"], effective_date=eff))
    db.commit()


@router.get("/hardware")
def hardware(db: Session = Depends(get_db)):
    return [{"id": h.id, "manufacturer": h.manufacturer, "model": h.model, "type": h.hardware_type,
             "specifications": h.specifications_json, "pricing": h.pricing_json, "source": h.source,
             "version": h.version} for h in db.query(HardwareCatalogRow)]


@router.get("/cloud-pricing")
def cloud_pricing(region: str | None = None, db: Session = Depends(get_db)):
    q = db.query(CloudPricing)
    if region:
        q = q.filter_by(region=region)
    return [{"provider": c.provider, "region": c.region, "instance_type": c.instance_type,
             "price_per_hour": c.price_per_hour, "effective_date": c.effective_date, "source": c.source} for c in q]


@router.get("/energy-pricing")
def energy_pricing(db: Session = Depends(get_db)):
    cat = default_catalog()
    return [{"region": e.region, "electricity_price_per_kwh": e.electricity_price_per_kwh, "currency": e.currency,
             "effective_date": e.effective_date, "pue": cat.regions.get(e.region, {}).get("pue"),
             "carbon_g_per_kwh": cat.regions.get(e.region, {}).get("carbon_g_per_kwh")}
            for e in db.query(EnergyPricing)]


@router.get("/catalog")
def full_catalog():
    return default_catalog().to_dict()


@router.get("/assumptions/defaults")
def default_assumptions():
    return {"defaults": EconomicsAssumptions().model_dump(),
            "schema": EconomicsAssumptions.model_json_schema()}


class EstimateIn(BaseModel):
    architecture_id: str | None = None
    graph: dict[str, Any] | None = None
    simulation_id: str | None = None
    assumptions: dict[str, Any] = Field(default_factory=dict)
    catalog_overrides: dict[str, Any] | None = None


@router.post("/estimate")
def estimate(body: EstimateIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    result = None
    project = None
    if body.simulation_id:
        run = require_simulation(db, body.simulation_id, user)
        res = db.query(SimulationResult).filter_by(simulation_run_id=run.id).first()
        result = res.full_result_json if res else None
        project = db.get(Project, run.project_id)
        graph = body.graph or db.get(ArchitectureVersion, run.architecture_version_id).graph_json
    elif body.architecture_id:
        row = require_architecture(db, body.architecture_id, user)
        project = db.get(Project, row.project_id)
        graph = body.graph or db.get(ArchitectureVersion, row.active_version_id).graph_json
    elif body.graph:
        graph = body.graph
    else:
        raise HTTPException(400, "provide architecture_id, simulation_id or graph")
    settings_json = (project.settings_json if project else {}) or {}
    assumptions = {**(settings_json.get("economics_assumptions") or {}), **body.assumptions}
    overrides = body.catalog_overrides or settings_json.get("catalog_overrides")
    return estimate_costs(parse_graph(graph), result, EconomicsAssumptions(**assumptions),
                          default_catalog().with_overrides(overrides))


class GPUEstimateIn(BaseModel):
    model: str = "llama-3.1-70b"
    gpu: str = "H100-SXM"
    gpu_count: int = 8
    tensor_parallel: int = 4
    pipeline_parallel: int = 1
    precision: str = "bf16"
    kv_cache_dtype: str = "bf16"
    input_tokens: float = 2000
    output_tokens: float = 300
    max_num_seqs: int = 256
    target_rps: float | None = None
    target_utilisation: float = 0.7


@router.post("/gpu-estimate")
def gpu_estimate(body: GPUEstimateIn):
    cat = default_catalog()
    try:
        p = build_profile(cat, body.model, body.gpu, body.gpu_count, body.tensor_parallel, body.pipeline_parallel,
                          body.precision, body.kv_cache_dtype)
    except KeyError as e:
        raise HTTPException(400, str(e.args[0]))
    out = {"profile": p.to_dict(), "performance": performance_estimate(p, body.input_tokens, body.output_tokens,
                                                                       body.max_num_seqs)}
    if body.target_rps:
        out["capacity_plan"] = capacity_plan(cat, body.model, body.gpu, body.target_rps, body.input_tokens,
                                             body.output_tokens, body.tensor_parallel, body.precision,
                                             body.target_utilisation, body.max_num_seqs,
                                             pipeline_parallel=body.pipeline_parallel)
    return out


@router.get("/llm-profiles")
def llm_profiles():
    return default_catalog().models_doc


@router.get("/compare-gpus")
def compare_gpus(model: str = "llama-3.1-70b", input_tokens: float = 2000, output_tokens: float = 300,
                 target_rps: float = 20):
    cat = default_catalog()
    out = []
    for gpu, g in cat.gpus.items():
        for tp in (1, 2, 4, 8):
            plan = capacity_plan(cat, model, gpu, target_rps, input_tokens, output_tokens, tp)
            if plan["fits"]:
                out.append({"gpu": gpu, "tensor_parallel": tp, "gpus_required": plan["gpus_required"],
                            "hourly_cost": plan["gpu_hourly_cost"],
                            "ttft_ms_unloaded": plan["estimate"]["ttft_ms_unloaded"],
                            "tpot_ms_unloaded": plan["estimate"]["tpot_ms_unloaded"],
                            "per_replica_rps": plan["per_replica_sustainable_rps"]})
                break
    return {"model": model, "target_rps": target_rps, "options": sorted(out, key=lambda x: x["hourly_cost"]),
            "basis": "analytical roofline estimate, smallest fitting tensor-parallel degree per GPU"}
