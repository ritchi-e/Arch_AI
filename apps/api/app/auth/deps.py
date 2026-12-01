from __future__ import annotations

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.auth.security import decode_token
from app.database.models import ArchitectureRow, Project, ProjectMember, SimulationRun, User
from app.database.session import get_db

bearer = HTTPBearer(auto_error=False)
ROLE_RANK = {"viewer": 0, "editor": 1, "owner": 2}


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)) -> User:
    if not creds:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "authentication required")
    uid = decode_token(creds.credentials)
    user = db.get(User, uid) if uid else None
    if not user:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or expired token")
    return user


def user_from_token(token: str | None, db: Session) -> User | None:
    uid = decode_token(token) if token else None
    return db.get(User, uid) if uid else None


def project_role(db: Session, project: Project, user: User) -> str | None:
    if project.owner_id == user.id:
        return "owner"
    m = db.query(ProjectMember).filter_by(project_id=project.id, user_id=user.id).first()
    if m:
        return m.role
    if project.visibility == "public":
        return "viewer"
    return None


def require_project(db: Session, project_id: str, user: User, min_role: str = "viewer") -> Project:
    p = db.get(Project, project_id)
    if not p:
        raise HTTPException(404, "project not found")
    role = project_role(db, p, user)
    if role is None:
        raise HTTPException(404, "project not found")
    if ROLE_RANK[role] < ROLE_RANK[min_role]:
        raise HTTPException(403, f"requires {min_role} role")
    return p


def require_architecture(db: Session, arch_id: str, user: User, min_role: str = "viewer") -> ArchitectureRow:
    a = db.get(ArchitectureRow, arch_id)
    if not a:
        raise HTTPException(404, "architecture not found")
    require_project(db, a.project_id, user, min_role)
    return a


def require_simulation(db: Session, sim_id: str, user: User, min_role: str = "viewer") -> SimulationRun:
    s = db.get(SimulationRun, sim_id)
    if not s:
        raise HTTPException(404, "simulation not found")
    require_project(db, s.project_id, user, min_role)
    return s
