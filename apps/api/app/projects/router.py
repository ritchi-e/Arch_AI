from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.auth.deps import current_user, project_role, require_project
from app.database.models import ArchitectureRow, Project, ProjectMember, SimulationRun, User
from app.database.session import get_db

router = APIRouter(prefix="/projects", tags=["projects"])


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    visibility: Literal["private", "public"] = "private"
    template: str | None = Field(None, description="Optional template id to create a first architecture from")


class ProjectPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = None
    visibility: Literal["private", "public"] | None = None
    settings: dict[str, Any] | None = Field(None, description="economics_assumptions, catalog_overrides, ...")


class MemberIn(BaseModel):
    email: str
    role: Literal["viewer", "editor"] = "viewer"


def project_out(db: Session, p: Project, user: User) -> dict:
    return {"id": p.id, "name": p.name, "description": p.description, "visibility": p.visibility,
            "owner_id": p.owner_id, "settings": p.settings_json or {}, "role": project_role(db, p, user),
            "created_at": p.created_at, "updated_at": p.updated_at,
            "architectures": db.query(ArchitectureRow).filter_by(project_id=p.id).count(),
            "simulations": db.query(SimulationRun).filter_by(project_id=p.id).count()}


@router.post("", status_code=201)
def create_project(body: ProjectIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = Project(owner_id=user.id, name=body.name, description=body.description, visibility=body.visibility,
                settings_json={})
    db.add(p)
    db.flush()
    db.add(ProjectMember(project_id=p.id, user_id=user.id, role="owner"))
    first_arch = None
    if body.template:
        from app.architectures.service import create_architecture
        from engine.templates import TEMPLATES, get_template
        if body.template not in TEMPLATES:
            raise HTTPException(400, f"unknown template {body.template}")
        t = get_template(body.template)
        first_arch = create_architecture(db, p.id, t["name"], t, user.id).id
    db.commit()
    out = project_out(db, p, user)
    out["first_architecture_id"] = first_arch
    return out


@router.get("")
def list_projects(db: Session = Depends(get_db), user: User = Depends(current_user)):
    member_ids = [m.project_id for m in db.query(ProjectMember).filter_by(user_id=user.id)]
    ps = db.query(Project).filter(or_(Project.owner_id == user.id, Project.id.in_(member_ids))) \
        .order_by(Project.updated_at.desc()).all()
    return [project_out(db, p, user) for p in ps]


@router.get("/{project_id}")
def get_project(project_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return project_out(db, require_project(db, project_id, user), user)


@router.patch("/{project_id}")
def patch_project(project_id: str, body: ProjectPatch, db: Session = Depends(get_db),
                  user: User = Depends(current_user)):
    p = require_project(db, project_id, user, "editor")
    if body.name is not None:
        p.name = body.name
    if body.description is not None:
        p.description = body.description
    if body.visibility is not None:
        p.visibility = body.visibility
    if body.settings is not None:
        if "economics_assumptions" in body.settings:
            from engine.economics.calculator import EconomicsAssumptions
            EconomicsAssumptions(**body.settings["economics_assumptions"])  # validate
        p.settings_json = {**(p.settings_json or {}), **body.settings}
    db.commit()
    return project_out(db, p, user)


@router.delete("/{project_id}", status_code=204)
def delete_project(project_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = require_project(db, project_id, user, "owner")
    db.delete(p)
    db.commit()


@router.get("/{project_id}/members")
def list_members(project_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_project(db, project_id, user)
    rows = db.query(ProjectMember, User).join(User, User.id == ProjectMember.user_id) \
        .filter(ProjectMember.project_id == project_id).all()
    return [{"user_id": u.id, "email": u.email, "name": u.name, "role": m.role} for m, u in rows]


@router.post("/{project_id}/members", status_code=201)
def add_member(project_id: str, body: MemberIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    require_project(db, project_id, user, "owner")
    u = db.query(User).filter_by(email=body.email.lower().strip()).first()
    if not u:
        raise HTTPException(404, "no user with that email")
    m = db.query(ProjectMember).filter_by(project_id=project_id, user_id=u.id).first()
    if m:
        m.role = body.role
    else:
        db.add(ProjectMember(project_id=project_id, user_id=u.id, role=body.role))
    db.commit()
    return {"user_id": u.id, "role": body.role}
