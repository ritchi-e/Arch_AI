from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.architectures.service import add_version
from app.assistant.service import respond
from app.assistant.tools import ToolContext
from app.auth.deps import current_user, require_architecture, require_project, require_simulation
from app.database.models import (
    ArchitectureRow, ArchitectureVersion, AssistantConversation, AssistantMessage, Project, Recommendation,
    SimulationResult, SimulationRun, User,
)
from app.database.session import get_db
from engine.analysis.advisor import generate_experiments, recommend, review_architecture
from engine.analysis.patch import PatchError, apply_patch, describe_patch
from engine.graph.models import Architecture, SimulationConfig

router = APIRouter(prefix="/assistant", tags=["assistant"])


class ConversationIn(BaseModel):
    project_id: str
    architecture_id: str | None = None
    simulation_id: str | None = None


class MessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=20_000)
    architecture_id: str | None = None
    simulation_id: str | None = None


def _conv_out(c: AssistantConversation) -> dict:
    return {"id": c.id, "project_id": c.project_id, "context": c.context_json, "created_at": c.created_at,
            "messages": [{"id": m.id, "role": m.role, "content": m.content, "tool_calls": m.tool_calls_json,
                          "created_at": m.created_at} for m in c.messages]}


@router.post("/conversations", status_code=201)
def create_conversation(body: ConversationIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_project(db, body.project_id, user)
    c = AssistantConversation(project_id=body.project_id, user_id=user.id,
                              context_json={"architecture_id": body.architecture_id,
                                            "simulation_id": body.simulation_id})
    db.add(c)
    db.commit()
    return _conv_out(c)


@router.get("/conversations")
def list_conversations(project_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_project(db, project_id, user)
    cs = db.query(AssistantConversation).filter_by(project_id=project_id, user_id=user.id) \
        .order_by(AssistantConversation.created_at.desc()).limit(50)
    return [{"id": c.id, "created_at": c.created_at, "context": c.context_json,
             "preview": next((m.content[:80] for m in c.messages if m.role == "user"), "")} for c in cs]


def _conv(db: Session, cid: str, user: User) -> AssistantConversation:
    c = db.get(AssistantConversation, cid)
    if not c or c.user_id != user.id:
        raise HTTPException(404, "conversation not found")
    require_project(db, c.project_id, user)
    return c


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return _conv_out(_conv(db, conversation_id, user))


@router.post("/conversations/{conversation_id}/messages")
def post_message(conversation_id: str, body: MessageIn, db: Session = Depends(get_db),
                 user: User = Depends(current_user)):
    c = _conv(db, conversation_id, user)
    ctx = dict(c.context_json or {})
    if body.architecture_id:
        require_architecture(db, body.architecture_id, user)
        ctx["architecture_id"] = body.architecture_id
    if body.simulation_id:
        require_simulation(db, body.simulation_id, user)
        ctx["simulation_id"] = body.simulation_id
    c.context_json = ctx
    history: list[dict[str, Any]] = []
    for m in c.messages:
        if m.api_content_json:
            history.extend(m.api_content_json)
    seq = len(c.messages)
    tools = ToolContext(db, user, c.project_id, ctx)
    out = respond(history, body.content, tools)
    turns = out.get("api_turns") or []
    db.add(AssistantMessage(conversation_id=c.id, seq=seq, role="user", content=body.content,
                            api_content_json=turns[:1] or None))
    msg = AssistantMessage(conversation_id=c.id, seq=seq + 1, role="assistant", content=out["text"],
                           tool_calls_json=out["tool_calls"], api_content_json=turns[1:] or None)
    db.add(msg)
    db.commit()
    return {"message": {"id": msg.id, "role": "assistant", "content": out["text"], "tool_calls": out["tool_calls"]},
            "engine": out.get("engine"), "experiments": tools.drafts, "context": ctx}


@router.post("/analyse/{simulation_id}")
def analyse(simulation_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    run = require_simulation(db, simulation_id, user)
    res = db.query(SimulationResult).filter_by(simulation_run_id=run.id).first()
    if not res:
        raise HTTPException(409, "simulation has no results yet")
    v = db.get(ArchitectureVersion, run.architecture_version_id)
    arch = Architecture(**(res.full_result_json.get("derived_architecture") or v.graph_json))
    recs = db.query(Recommendation).filter_by(simulation_run_id=run.id).all()
    if not recs:
        for rec in recommend(arch, res.full_result_json):
            db.add(Recommendation(simulation_run_id=run.id, recommendation_type=rec["type"], explanation=rec["problem"],
                                  evidence_json=rec["evidence"], proposed_changes_json=rec["patch"], details_json=rec,
                                  confidence=rec["confidence"]))
        db.commit()
        recs = db.query(Recommendation).filter_by(simulation_run_id=run.id).all()
    base = {k: res.full_result_json["run"]["config"][k] for k in ("duration_s", "warmup_s", "seed", "workloads")}
    return {"simulation_id": run.id,
            "observed": {"summary": res.summary_json, "bottlenecks": res.bottlenecks_json},
            "review": review_architecture(arch),
            "recommendations": [{"recommendation_id": r.id, "status": r.status,
                                 "patch_description": describe_patch(r.proposed_changes_json),
                                 **{k: x for k, x in r.details_json.items() if k != "id"}} for r in recs],
            "experiments": generate_experiments(arch, base, res.full_result_json),
            "labels": {"observed": "from this simulation run", "expected_effect": "model-based estimate"}}


@router.post("/recommendations/{recommendation_id}/apply")
def apply(recommendation_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Apply a recommendation's patch as a NEW architecture version (never edits in place)."""
    rec = db.get(Recommendation, recommendation_id)
    if not rec:
        raise HTTPException(404, "recommendation not found")
    run = require_simulation(db, rec.simulation_run_id, user, "editor")
    base_v = db.get(ArchitectureVersion, run.architecture_version_id)
    row = db.get(ArchitectureRow, base_v.architecture_id)
    try:
        new_arch = apply_patch(Architecture(**base_v.graph_json), rec.proposed_changes_json)
    except PatchError as e:
        raise HTTPException(409, f"cannot apply: {e}")
    from engine.graph.validator import validate_architecture
    rep = validate_architecture(new_arch, for_simulation=True)
    if not rep.valid:
        raise HTTPException(409, {"message": "patched architecture is invalid", "validation": rep.to_dict()})
    v = add_version(db, row, new_arch, user.id, f"Applied: {rec.details_json.get('suggested_change', rec.id)}",
                    parent=base_v.id)
    rec.status = "applied"
    rec.applied_version_id = v.id
    db.commit()
    return {"architecture_id": row.id, "version_id": v.id, "version_number": v.version_number,
            "changes": describe_patch(rec.proposed_changes_json)}


class ExperimentRun(BaseModel):
    architecture_id: str
    version_id: str | None = None
    name: str = "Experiment"
    config: dict[str, Any] = Field(default_factory=dict)
    patch: list[dict[str, Any]] | None = None


@router.post("/experiments/run", status_code=202)
def run_experiment(body: ExperimentRun, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Start an experiment the user confirmed. A patch is applied as a new version first."""
    from app.simulations.router import launch, run_out
    row = require_architecture(db, body.architecture_id, user, "editor")
    v = db.get(ArchitectureVersion, body.version_id or row.active_version_id)
    if body.patch:
        try:
            new_arch = apply_patch(Architecture(**v.graph_json), body.patch)
        except PatchError as e:
            raise HTTPException(409, str(e))
        v = add_version(db, row, new_arch, user.id, f"Experiment: {body.name}", parent=v.id)
        db.commit()
    cfg = SimulationConfig(**body.config)
    run = launch(db, db.get(Project, row.project_id), v, cfg, user, body.name)
    return run_out(run, db)
