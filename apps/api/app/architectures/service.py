from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database.models import ArchitectureRow, ArchitectureVersion
from engine.graph.models import Architecture


def parse_graph(graph: dict[str, Any]) -> Architecture:
    g = dict(graph)
    sim = g.pop("simulation", None)
    if sim:  # templates carry a suggested simulation config; keep it with the graph
        g["metadata"] = {**(g.get("metadata") or {}), "simulation": sim}
    try:
        return Architecture(**g)
    except ValidationError as e:
        raise HTTPException(422, {"message": "invalid architecture graph",
                                  "errors": [{"loc": list(x["loc"]), "msg": x["msg"]} for x in e.errors()]})


def create_architecture(db: Session, project_id: str, name: str, graph: dict, user_id: str | None) -> ArchitectureRow:
    arch = parse_graph(graph)
    arch.name = name or arch.name
    row = ArchitectureRow(project_id=project_id, name=arch.name)
    db.add(row)
    db.flush()
    add_version(db, row, arch, user_id, "Initial version")
    return row


def add_version(db: Session, row: ArchitectureRow, arch: Architecture, user_id: str | None, label: str = "",
                parent: str | None = None) -> ArchitectureVersion:
    n = (db.query(func.max(ArchitectureVersion.version_number)).filter_by(architecture_id=row.id).scalar() or 0) + 1
    arch.id = row.id
    v = ArchitectureVersion(architecture_id=row.id, version_number=n, graph_json=arch.model_dump(mode="json"),
                            schema_version=arch.schema_version, label=label, created_by=user_id,
                            parent_version_id=parent or row.active_version_id)
    db.add(v)
    db.flush()
    row.active_version_id = v.id
    return v


def version_out(v: ArchitectureVersion, include_graph: bool = True) -> dict:
    d = {"id": v.id, "architecture_id": v.architecture_id, "version_number": v.version_number, "label": v.label,
         "schema_version": v.schema_version, "parent_version_id": v.parent_version_id, "created_at": v.created_at,
         "components": len(v.graph_json.get("nodes", []))}
    if include_graph:
        d["graph"] = v.graph_json
    return d


def arch_out(db: Session, row: ArchitectureRow) -> dict:
    v = db.get(ArchitectureVersion, row.active_version_id) if row.active_version_id else None
    return {"id": row.id, "project_id": row.project_id, "name": row.name, "created_at": row.created_at,
            "active_version": version_out(v) if v else None,
            "version_count": db.query(ArchitectureVersion).filter_by(architecture_id=row.id).count()}
