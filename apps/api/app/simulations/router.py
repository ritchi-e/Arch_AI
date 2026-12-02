from __future__ import annotations

import asyncio
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app.auth.deps import current_user, require_architecture, require_project, require_simulation, user_from_token
from app.config import settings
from app.database.models import (
    ArchitectureRow, ArchitectureVersion, Project, Recommendation, SimulationEvent, SimulationResult, SimulationRun, User,
    Workload,
)
from app.database.session import SessionLocal, get_db
from app.simulations.manager import manager
from app.simulations.report import build_report
from engine import ENGINE_VERSION
from engine.analysis.advisor import compare_results
from engine.core.simulator import default_workloads
from engine.economics.calculator import EconomicsAssumptions, estimate_costs
from engine.graph.models import Architecture, SimulationConfig
from engine.graph.validator import validate_architecture

router = APIRouter(tags=["simulations"])


class SimulationIn(BaseModel):
    architecture_id: str
    version_id: str | None = None
    name: str = ""
    config: dict[str, Any] = Field(default_factory=dict)
    workload_ids: list[str] = Field(default_factory=list, description="Saved workloads to add to config.workloads")
    execution_mode: Literal["simulated", "real", "hybrid"] = "simulated"
    approved_real_execution: bool = Field(False, description="Explicit approval to deploy/run real components")
    replications: int = Field(1, ge=1, le=20)
    real_requests: int = Field(30, ge=1, le=1000)
    real_concurrency: int = Field(4, ge=1, le=64)


def run_out(r: SimulationRun, db: Session | None = None) -> dict:
    d = {"id": r.id, "project_id": r.project_id, "architecture_version_id": r.architecture_version_id, "name": r.name,
         "execution_mode": r.execution_mode, "status": r.status, "engine_version": r.engine_version,
         "configuration": r.configuration_json, "random_seed": r.random_seed, "progress": r.progress,
         "error": r.error, "created_at": r.created_at, "started_at": r.started_at, "completed_at": r.completed_at}
    if db is not None:
        v = db.get(ArchitectureVersion, r.architecture_version_id)
        if v:
            d["architecture_id"] = v.architecture_id
            d["version_number"] = v.version_number
            a = db.get(ArchitectureRow, v.architecture_id)
            d["architecture_name"] = a.name if a else None
        res = db.query(SimulationResult).filter_by(simulation_run_id=r.id).first()
        if res:
            s = res.summary_json
            d["summary"] = {"throughput_rps": s["throughput_rps"], "error_rate": s["error_rate"],
                            "latency_ms": s["latency_ms"], "requests": s["requests"]}
            d["hourly_cost"] = res.cost_summary_json.get("hourly_cost")
    return d


def launch(db: Session, project: Project, version: ArchitectureVersion, cfg: SimulationConfig, user: User,
           name: str = "", mode: str = "simulated", approved: bool = False, replications: int = 1,
           real_requests: int = 30, real_concurrency: int = 4) -> SimulationRun:
    arch = Architecture(**version.graph_json)
    rep = validate_architecture(arch, for_simulation=True)
    if not rep.valid:
        raise HTTPException(422, {"message": "architecture is invalid", "validation": rep.to_dict()})
    if mode != "simulated":
        if not settings.allow_real_execution:
            raise HTTPException(403, "real execution is disabled on this server")
        if not approved:
            raise HTTPException(400, "real/hybrid execution deploys and calls real software; "
                                     "set approved_real_execution=true to confirm")
        from adapters.hybrid import check_adapter_settings
        problems = check_adapter_settings(arch)
        if problems:
            raise HTTPException(422, {"message": "adapter settings contain secrets", "problems": problems})
    if not cfg.workloads:
        cfg.workloads = default_workloads(arch)
    run = SimulationRun(project_id=project.id, architecture_version_id=version.id, name=name,
                        execution_mode=mode, status="queued", engine_version=ENGINE_VERSION,
                        configuration_json=cfg.model_dump(mode="json"), random_seed=cfg.seed, created_by=user.id)
    db.add(run)
    db.commit()
    s = project.settings_json or {}
    manager.submit(run.id, version.graph_json, cfg.model_dump(mode="json"), {
        "execution_mode": mode, "approved_real_execution": approved, "replications": replications,
        "economics": s.get("economics_assumptions"), "catalog_overrides": s.get("catalog_overrides"),
        "real_requests": real_requests, "real_concurrency": real_concurrency})
    return run


@router.post("/simulations", status_code=202)
def create(body: SimulationIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    row = require_architecture(db, body.architecture_id, user, "editor")
    project = db.get(Project, row.project_id)
    v = db.get(ArchitectureVersion, body.version_id or row.active_version_id)
    if not v or v.architecture_id != row.id:
        raise HTTPException(404, "architecture version not found")
    cfg_json = dict(body.config)
    if not cfg_json.get("workloads") and v.graph_json.get("metadata", {}).get("simulation"):
        cfg_json = {**v.graph_json["metadata"]["simulation"], **cfg_json}
    try:
        cfg = SimulationConfig(**cfg_json)
    except ValidationError as e:
        raise HTTPException(422, [{"loc": list(x["loc"]), "msg": x["msg"]} for x in e.errors()])
    for wid in body.workload_ids:
        w = db.get(Workload, wid)
        if not w or w.project_id != project.id:
            raise HTTPException(404, f"workload {wid} not found")
        cfg.workloads.append(SimulationConfig(workloads=[w.config_json]).workloads[0])
    run = launch(db, project, v, cfg, user, body.name, body.execution_mode, body.approved_real_execution,
                 body.replications, body.real_requests, body.real_concurrency)
    return run_out(run, db)


@router.get("/projects/{project_id}/simulations")
def list_for_project(project_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_project(db, project_id, user)
    runs = db.query(SimulationRun).filter_by(project_id=project_id).order_by(SimulationRun.created_at.desc()).limit(200)
    return [run_out(r, db) for r in runs]


@router.get("/simulations/compare")
def compare(a: str, b: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    ra, rb = require_simulation(db, a, user), require_simulation(db, b, user)
    xa = db.query(SimulationResult).filter_by(simulation_run_id=ra.id).first()
    xb = db.query(SimulationResult).filter_by(simulation_run_id=rb.id).first()
    if not xa or not xb:
        raise HTTPException(409, "both simulations must be completed")
    out = compare_results(xa.full_result_json, xb.full_result_json, xa.cost_summary_json, xb.cost_summary_json)
    out["a"], out["b"] = run_out(ra, db), run_out(rb, db)
    return out


@router.get("/simulations/{simulation_id}")
def get(simulation_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return run_out(require_simulation(db, simulation_id, user), db)


@router.post("/simulations/{simulation_id}/pause")
def pause(simulation_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_simulation(db, simulation_id, user, "editor")
    if not manager.pause(simulation_id):
        raise HTTPException(409, "simulation is not running")
    return {"status": "paused"}


@router.post("/simulations/{simulation_id}/resume")
def resume(simulation_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_simulation(db, simulation_id, user, "editor")
    if not manager.resume(simulation_id):
        raise HTTPException(409, "simulation is not running")
    return {"status": "running"}


@router.post("/simulations/{simulation_id}/cancel")
def cancel(simulation_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_simulation(db, simulation_id, user, "editor")
    if not manager.cancel(simulation_id):
        raise HTTPException(409, "simulation is not active")
    return {"status": "cancelling"}


@router.delete("/simulations/{simulation_id}", status_code=204)
def delete(simulation_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    r = require_simulation(db, simulation_id, user, "editor")
    if r.status in ("running", "queued", "paused"):
        raise HTTPException(409, "cancel the simulation first")
    db.delete(r)
    db.commit()


def _result(db: Session, run: SimulationRun) -> SimulationResult:
    res = db.query(SimulationResult).filter_by(simulation_run_id=run.id).first()
    if not res:
        raise HTTPException(409, f"simulation is {run.status}; results are not available")
    return res


@router.get("/simulations/{simulation_id}/results")
def results(simulation_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    run = require_simulation(db, simulation_id, user)
    res = _result(db, run)
    return {"simulation": run_out(run, db), **res.full_result_json}


@router.get("/simulations/{simulation_id}/metrics")
def metrics(simulation_id: str, component_id: str | None = None, metric: str | None = None,
            db: Session = Depends(get_db), user: User = Depends(current_user)):
    run = require_simulation(db, simulation_id, user)
    ts = _result(db, run).full_result_json["timeseries"]
    if component_id is None:
        return ts if metric is None else {"t": ts["t"], "global": {metric: ts["global"].get(metric)}}
    comp = ts["components"].get(component_id)
    if comp is None:
        raise HTTPException(404, "component not in this run")
    return {"t": ts["t"], "component_id": component_id,
            "series": comp if metric is None else {metric: comp.get(metric)}}


@router.get("/simulations/{simulation_id}/events")
def events(simulation_id: str, event_type: str | None = None, component_id: str | None = None,
           limit: int = Query(1000, le=5000), db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_simulation(db, simulation_id, user)
    q = db.query(SimulationEvent).filter_by(simulation_run_id=simulation_id)
    if event_type:
        q = q.filter_by(event_type=event_type)
    if component_id:
        q = q.filter_by(component_id=component_id)
    return [{"t": e.event_timestamp, "type": e.event_type, "component": e.component_id, "payload": e.event_payload}
            for e in q.order_by(SimulationEvent.event_timestamp).limit(limit)]


@router.get("/simulations/{simulation_id}/costs")
def costs(simulation_id: str, recompute: bool = False, db: Session = Depends(get_db),
          user: User = Depends(current_user)):
    run = require_simulation(db, simulation_id, user)
    res = _result(db, run)
    if not recompute:
        return res.cost_summary_json
    p = db.get(Project, run.project_id)
    v = db.get(ArchitectureVersion, run.architecture_version_id)
    from engine.catalog import default_catalog
    s = p.settings_json or {}
    return estimate_costs(Architecture(**v.graph_json), res.full_result_json,
                          EconomicsAssumptions(**(s.get("economics_assumptions") or {})),
                          default_catalog().with_overrides(s.get("catalog_overrides")))


@router.get("/simulations/{simulation_id}/recommendations")
def recommendations(simulation_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_simulation(db, simulation_id, user)
    return [{"id": r.id, "status": r.status, "applied_version_id": r.applied_version_id, **r.details_json}
            | {"id": r.id} for r in db.query(Recommendation).filter_by(simulation_run_id=simulation_id)]


@router.get("/simulations/{simulation_id}/report", response_class=PlainTextResponse)
def report(simulation_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    run = require_simulation(db, simulation_id, user)
    res = _result(db, run)
    v = db.get(ArchitectureVersion, run.architecture_version_id)
    recs = [r.details_json for r in db.query(Recommendation).filter_by(simulation_run_id=run.id)]
    return build_report(run, res.full_result_json, v.graph_json, recs)


def _otlp(run: SimulationRun, db: Session) -> dict:
    from engine.metrics.otlp import to_otlp
    res = _result(db, run)
    graph = db.get(ArchitectureVersion, run.architecture_version_id).graph_json
    started = run.started_at or run.created_at
    return to_otlp(res.full_result_json, run.id, started.timestamp() if started else 0.0,
                   {n["id"]: n["type"] for n in graph.get("nodes", [])})


@router.get("/simulations/{simulation_id}/traces/otlp")
def traces_otlp(simulation_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Sampled request traces as OTLP/JSON (load into Jaeger, Tempo or any OpenTelemetry collector)."""
    return _otlp(require_simulation(db, simulation_id, user), db)


@router.post("/simulations/{simulation_id}/traces/export")
def traces_export(simulation_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Push sampled traces to the operator-configured collector (ARCHSIM_OTLP_ENDPOINT); never a user-supplied URL."""
    if not settings.otlp_endpoint:
        raise HTTPException(409, "no OTLP endpoint configured (set ARCHSIM_OTLP_ENDPOINT)")
    import httpx
    body = _otlp(require_simulation(db, simulation_id, user), db)
    spans = sum(len(ss["spans"]) for rs in body["resourceSpans"] for ss in rs["scopeSpans"])
    try:
        r = httpx.post(settings.otlp_endpoint.rstrip("/") + "/v1/traces", json=body, timeout=10)
    except httpx.HTTPError as e:
        raise HTTPException(502, f"collector unreachable: {type(e).__name__}")
    if r.status_code >= 400:
        raise HTTPException(502, f"collector returned HTTP {r.status_code}")
    return {"exported_spans": spans, "endpoint": settings.otlp_endpoint}


@router.websocket("/ws/simulations/{simulation_id}")
async def ws(websocket: WebSocket, simulation_id: str, token: str | None = None):
    db = SessionLocal()
    try:
        user = user_from_token(token, db)
        if not user:
            await websocket.close(code=4401)
            return
        try:
            run = require_simulation(db, simulation_id, user)
        except HTTPException:
            await websocket.close(code=4404)
            return
        status = run.status
    finally:
        db.close()
    await websocket.accept()
    if status in ("completed", "failed", "cancelled"):
        await websocket.send_json({"type": f"simulation.{status if status != 'failed' else 'error'}",
                                   "simulation_id": simulation_id})
        await websocket.close()
        return
    q = manager.subscribe(simulation_id)
    # late subscribers first get the run's current state, so no lifecycle event is missed
    h = manager.active.get(simulation_id)
    if status == "running" or h is not None:
        await websocket.send_json({"type": "simulation.started", "simulation_id": simulation_id, "replay": True})
        if h is not None and getattr(h, "last", None):
            await websocket.send_json(h.last)
    else:
        await websocket.send_json({"type": "simulation.status", "simulation_id": simulation_id, "stage": status})
    try:
        while True:
            try:
                msg = await asyncio.wait_for(q.get(), timeout=15)
            except asyncio.TimeoutError:
                await websocket.send_json({"type": "ping"})
                continue
            await websocket.send_json(msg)
            if msg["type"] in ("simulation.completed", "simulation.error", "simulation.cancelled"):
                break
    except WebSocketDisconnect:
        pass
    finally:
        manager.unsubscribe(simulation_id, q)
    try:
        await websocket.close()
    except RuntimeError:
        pass
