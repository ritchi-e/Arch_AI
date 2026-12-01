from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.architectures.service import add_version, arch_out, create_architecture, parse_graph, version_out
from app.auth.deps import current_user, require_architecture, require_project
from app.database.models import ArchitectureRow, ArchitectureVersion, User
from app.database.session import get_db
from engine.analysis.advisor import review_architecture
from engine.graph.validator import validate_architecture
from engine.templates import get_template, list_templates

router = APIRouter(tags=["architectures"])


class ArchitectureIn(BaseModel):
    name: str = Field("Untitled architecture", max_length=200)
    graph: dict[str, Any] | None = None
    template: str | None = None


class ArchitecturePut(BaseModel):
    graph: dict[str, Any]
    label: str = ""
    name: str | None = None


class VersionIn(BaseModel):
    graph: dict[str, Any] | None = None
    label: str = ""


@router.get("/templates")
def templates():
    return list_templates()


@router.get("/templates/{template_id}")
def template(template_id: str):
    try:
        return get_template(template_id)
    except KeyError:
        raise HTTPException(404, "unknown template")


@router.post("/projects/{project_id}/architectures", status_code=201)
def create(project_id: str, body: ArchitectureIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_project(db, project_id, user, "editor")
    graph = body.graph
    if body.template:
        try:
            graph = get_template(body.template)
        except KeyError:
            raise HTTPException(400, "unknown template")
    row = create_architecture(db, project_id, body.name if body.graph or not body.template else graph["name"],
                              graph or {"nodes": [], "edges": []}, user.id)
    db.commit()
    return arch_out(db, row)


@router.get("/projects/{project_id}/architectures")
def list_for_project(project_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_project(db, project_id, user)
    rows = db.query(ArchitectureRow).filter_by(project_id=project_id).order_by(ArchitectureRow.created_at).all()
    out = []
    for r in rows:
        d = arch_out(db, r)
        if d["active_version"]:
            d["active_version"].pop("graph")
        out.append(d)
    return out


@router.get("/architectures/{architecture_id}")
def get(architecture_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return arch_out(db, require_architecture(db, architecture_id, user))


@router.put("/architectures/{architecture_id}")
def put(architecture_id: str, body: ArchitecturePut, db: Session = Depends(get_db),
        user: User = Depends(current_user)):
    """Save the graph. Every save creates a new immutable version (saved runs keep pointing at theirs)."""
    row = require_architecture(db, architecture_id, user, "editor")
    arch = parse_graph(body.graph)
    if body.name:
        row.name = body.name
    arch.name = row.name
    current = db.get(ArchitectureVersion, row.active_version_id) if row.active_version_id else None
    if current and current.graph_json == arch.model_dump(mode="json") | {"id": row.id}:
        return arch_out(db, row)
    add_version(db, row, arch, user.id, body.label or "Saved from editor")
    db.commit()
    return arch_out(db, row)


@router.delete("/architectures/{architecture_id}", status_code=204)
def delete(architecture_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    row = require_architecture(db, architecture_id, user, "editor")
    from app.database.models import SimulationRun
    vids = [v.id for v in db.query(ArchitectureVersion).filter_by(architecture_id=row.id)]
    if db.query(SimulationRun).filter(SimulationRun.architecture_version_id.in_(vids)).count():
        raise HTTPException(409, "architecture has simulation runs; delete those first")
    db.delete(row)
    db.commit()


@router.post("/architectures/{architecture_id}/validate")
def validate(architecture_id: str, body: dict[str, Any] | None = None, db: Session = Depends(get_db),
             user: User = Depends(current_user)):
    row = require_architecture(db, architecture_id, user)
    graph = (body or {}).get("graph") or db.get(ArchitectureVersion, row.active_version_id).graph_json
    arch = parse_graph(graph)
    rep = validate_architecture(arch, for_simulation=True).to_dict()
    rep["review"] = review_architecture(arch) if rep["valid"] else []
    return rep


@router.post("/architectures/validate")
def validate_graph(body: dict[str, Any], user: User = Depends(current_user)):
    arch = parse_graph(body.get("graph", body))
    rep = validate_architecture(arch, for_simulation=True).to_dict()
    rep["review"] = review_architecture(arch) if rep["valid"] else []
    return rep


@router.post("/architectures/{architecture_id}/versions", status_code=201)
def new_version(architecture_id: str, body: VersionIn, db: Session = Depends(get_db),
                user: User = Depends(current_user)):
    row = require_architecture(db, architecture_id, user, "editor")
    graph = body.graph or db.get(ArchitectureVersion, row.active_version_id).graph_json
    v = add_version(db, row, parse_graph(graph), user.id, body.label)
    db.commit()
    return version_out(v)


@router.get("/architectures/{architecture_id}/versions")
def versions(architecture_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_architecture(db, architecture_id, user)
    vs = db.query(ArchitectureVersion).filter_by(architecture_id=architecture_id) \
        .order_by(ArchitectureVersion.version_number.desc()).all()
    return [version_out(v, False) for v in vs]


@router.get("/architectures/{architecture_id}/versions/{version_id}")
def version(architecture_id: str, version_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_architecture(db, architecture_id, user)
    v = db.get(ArchitectureVersion, version_id)
    if not v or v.architecture_id != architecture_id:
        raise HTTPException(404, "version not found")
    return version_out(v)


@router.post("/architectures/{architecture_id}/versions/{version_id}/activate")
def activate(architecture_id: str, version_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    row = require_architecture(db, architecture_id, user, "editor")
    v = db.get(ArchitectureVersion, version_id)
    if not v or v.architecture_id != architecture_id:
        raise HTTPException(404, "version not found")
    row.active_version_id = v.id
    db.commit()
    return arch_out(db, row)


@router.post("/architectures/{architecture_id}/duplicate", status_code=201)
def duplicate(architecture_id: str, body: dict[str, Any] | None = None, db: Session = Depends(get_db),
              user: User = Depends(current_user)):
    row = require_architecture(db, architecture_id, user, "editor")
    v = db.get(ArchitectureVersion, row.active_version_id)
    new = create_architecture(db, row.project_id, (body or {}).get("name") or f"{row.name} (copy)", v.graph_json,
                              user.id)
    db.commit()
    return arch_out(db, new)


@router.get("/architectures/{architecture_id}/export")
def export(architecture_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    row = require_architecture(db, architecture_id, user)
    return db.get(ArchitectureVersion, row.active_version_id).graph_json
