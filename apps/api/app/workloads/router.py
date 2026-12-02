from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app.auth.deps import current_user, require_project
from app.database.models import User, Workload
from app.database.session import get_db
from engine.graph.models import WorkloadSource
from engine.workloads.generator import rate_at

router = APIRouter(prefix="/workloads", tags=["workloads"])

TEMPLATES = [
    {"id": "steady", "name": "Steady traffic", "config": {"pattern": {"type": "constant", "rps": 200}}},
    {"id": "ramp", "name": "Linear ramp-up", "config": {"pattern": {"type": "ramp", "rps": 100, "peak_rps": 2000}}},
    {"id": "spike", "name": "Sudden spike", "config": {"pattern": {"type": "spike", "rps": 200, "peak_rps": 2000,
                                                                  "start_s": 30, "duration_s": 15}}},
    {"id": "daily", "name": "Periodic (diurnal)", "config": {"pattern": {"type": "periodic", "rps": 100,
                                                                         "peak_rps": 800, "duration_s": 60}}},
    {"id": "flash", "name": "Flash crowd", "config": {"pattern": {"type": "flash_crowd", "rps": 100,
                                                                  "peak_rps": 3000, "start_s": 20, "duration_s": 30}}},
    {"id": "noisy", "name": "Random", "config": {"pattern": {"type": "random", "rps": 300, "noise": 0.4}}},
    {"id": "users", "name": "Closed-loop users", "config": {"mode": "closed", "concurrent_users": 500,
                                                            "think_time_ms": {"type": "exponential", "mean": 2000}}},
    {"id": "chat", "name": "LLM chat", "config": {"pattern": {"type": "constant", "rps": 20}, "ai": {
        "input_tokens": {"type": "lognormal", "mean": 800, "cv": 0.6},
        "output_tokens": {"type": "lognormal", "mean": 300, "cv": 0.5}}}},
    {"id": "long_context", "name": "Long-context RAG", "config": {"pattern": {"type": "constant", "rps": 10}, "ai": {
        "input_tokens": {"type": "lognormal", "mean": 12000, "cv": 0.4},
        "output_tokens": {"type": "lognormal", "mean": 400, "cv": 0.5}}}},
]


class WorkloadIn(BaseModel):
    project_id: str
    name: str = Field(min_length=1, max_length=200)
    config: dict[str, Any]


class WorkloadPut(BaseModel):
    name: str | None = None
    config: dict[str, Any] | None = None


def _validate(cfg: dict) -> dict:
    try:
        return WorkloadSource(**cfg).model_dump(mode="json")
    except ValidationError as e:
        raise HTTPException(422, [{"loc": list(x["loc"]), "msg": x["msg"]} for x in e.errors()])


def _out(w: Workload) -> dict:
    return {"id": w.id, "project_id": w.project_id, "name": w.name, "config": w.config_json, "created_at": w.created_at}


@router.get("/templates")
def templates():
    return TEMPLATES


@router.post("/preview")
def preview(body: dict[str, Any], duration_s: float = 120, points: int = 120):
    wl = WorkloadSource(**body)
    return {"t": [duration_s * i / points for i in range(points + 1)],
            "rps": [rate_at(wl.pattern, duration_s * i / points, duration_s) for i in range(points + 1)]}


class K6In(BaseModel):
    workload: dict[str, Any]
    target_url: str = Field("http://localhost:8080/", description="Default target; override with TARGET_URL at run time")
    duration_s: float = Field(120, gt=0, le=86_400)
    method: Literal["GET", "POST"] = "GET"


@router.post("/k6", response_class=PlainTextResponse)
def export_k6(body: K6In):
    """k6 script reproducing a workload's arrival process against a real service."""
    from engine.workloads.k6 import to_k6
    return to_k6(WorkloadSource(**body.workload), body.target_url, body.duration_s, method=body.method)


@router.post("", status_code=201)
def create(body: WorkloadIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_project(db, body.project_id, user, "editor")
    w = Workload(project_id=body.project_id, name=body.name, config_json=_validate(body.config))
    db.add(w)
    db.commit()
    return _out(w)


@router.get("/project/{project_id}")
def list_for_project(project_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_project(db, project_id, user)
    return [_out(w) for w in db.query(Workload).filter_by(project_id=project_id)]


@router.get("/{workload_id}")
def get(workload_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    w = db.get(Workload, workload_id)
    if not w:
        raise HTTPException(404, "workload not found")
    require_project(db, w.project_id, user)
    return _out(w)


@router.put("/{workload_id}")
def put(workload_id: str, body: WorkloadPut, db: Session = Depends(get_db), user: User = Depends(current_user)):
    w = db.get(Workload, workload_id)
    if not w:
        raise HTTPException(404, "workload not found")
    require_project(db, w.project_id, user, "editor")
    if body.name:
        w.name = body.name
    if body.config is not None:
        w.config_json = _validate(body.config)
    db.commit()
    return _out(w)
