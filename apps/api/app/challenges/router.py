from __future__ import annotations

import json
import operator
from functools import lru_cache
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.architectures.service import create_architecture
from app.auth.deps import current_user, require_project, require_simulation
from app.config import settings
from app.database.models import ChallengeAttempt, SimulationResult, User
from app.database.session import get_db
from engine.templates import get_template

router = APIRouter(prefix="/challenges", tags=["challenges"])
OPS = {"<=": operator.le, ">=": operator.ge, "<": operator.lt, ">": operator.gt}


@lru_cache(maxsize=1)
def load_challenges() -> dict[str, dict[str, Any]]:
    out = {}
    for p in sorted(settings.challenges_dir.glob("*/*.json")):
        c = json.loads(p.read_text())
        c["level"] = p.parent.name
        out[c["id"]] = c
    return out


def metric_value(result: dict, metric: str) -> float | None:
    s = result["summary"]
    costs = result.get("costs", {})
    table = {
        "latency_p50_ms": s["latency_ms"]["p50"], "latency_p95_ms": s["latency_ms"]["p95"],
        "latency_p99_ms": s["latency_ms"]["p99"], "error_rate": s["error_rate"],
        "throughput_rps": s["throughput_rps"], "hourly_cost": costs.get("hourly_cost"),
        "monthly_cost": costs.get("monthly_cost"),
        "cost_per_million_requests": costs.get("unit_economics", {}).get("cost_per_million_successful_requests"),
        "cost_per_million_tokens": costs.get("unit_economics", {}).get("cost_per_million_generated_tokens"),
        "async_latency_p99_ms": s["async_latency_ms"]["p99"],
    }
    if metric.startswith("component:"):
        _, cid, key = metric.split(":")
        c = result["components"].get(cid)
        return c.get(key) if c else None
    return table.get(metric)


@router.get("")
def list_all():
    return [{k: c[k] for k in ("id", "title", "level", "summary", "goals", "tags") if k in c}
            for c in load_challenges().values()]


@router.get("/{challenge_id}")
def get(challenge_id: str):
    c = load_challenges().get(challenge_id)
    if not c:
        raise HTTPException(404, "challenge not found")
    return c


class StartIn(BaseModel):
    project_id: str


@router.post("/{challenge_id}/start", status_code=201)
def start(challenge_id: str, body: StartIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    c = get(challenge_id)
    require_project(db, body.project_id, user, "editor")
    graph = c.get("architecture") or get_template(c["template"])
    graph = dict(graph)
    graph["simulation"] = c["simulation"]
    graph.setdefault("metadata", {})["challenge_id"] = challenge_id
    row = create_architecture(db, body.project_id, f"Challenge: {c['title']}", graph, user.id)
    db.commit()
    return {"architecture_id": row.id}


class EvaluateIn(BaseModel):
    simulation_id: str


@router.post("/{challenge_id}/evaluate")
def evaluate(challenge_id: str, body: EvaluateIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    c = get(challenge_id)
    run = require_simulation(db, body.simulation_id, user)
    res = db.query(SimulationResult).filter_by(simulation_run_id=run.id).first()
    if not res:
        raise HTTPException(409, "simulation not completed")
    result = res.full_result_json
    # the run must use the challenge workload (same patterns), otherwise goals are meaningless
    want = c["simulation"].get("workloads", [])
    got = result["run"]["workloads"]
    same_load = all(any(g["pattern"]["type"] == w["pattern"]["type"] and
                        abs(g["pattern"]["rps"] - w["pattern"]["rps"]) < 1e-6 for g in got) for w in want)
    checks = []
    for goal in c["goals"]:
        v = metric_value(result, goal["metric"])
        ok = v is not None and OPS[goal["op"]](v, goal["value"])
        checks.append({**goal, "actual": v, "passed": ok})
    failures = [f for f in c["simulation"].get("failures", [])]
    same_failures = all(any(f2.get("target") == f.get("target") and f2.get("kind") == f.get("kind")
                            for f2 in result["run"]["config"]["failures"]) for f in failures)
    passed = all(x["passed"] for x in checks) and same_load and same_failures
    cost = metric_value(result, "hourly_cost") or 0
    score = round((1000 / (1 + cost)) if passed else 0, 2)
    db.add(ChallengeAttempt(challenge_id=challenge_id, user_id=user.id, simulation_run_id=run.id, passed=passed,
                            score=score, results_json={"checks": checks}))
    db.commit()
    return {"passed": passed, "score": score, "checks": checks, "workload_matches": same_load,
            "failures_match": same_failures}


@router.get("/{challenge_id}/leaderboard")
def leaderboard(challenge_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = db.query(ChallengeAttempt.user_id, func.max(ChallengeAttempt.score)) \
        .filter_by(challenge_id=challenge_id, passed=True).group_by(ChallengeAttempt.user_id) \
        .order_by(func.max(ChallengeAttempt.score).desc()).limit(20).all()
    out = []
    for uid, score in rows:
        u = db.get(User, uid)
        out.append({"user": u.name if u else "?", "score": score, "you": uid == user.id})
    return out
