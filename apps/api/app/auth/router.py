from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.deps import current_user
from app.auth.security import create_token, hash_password, verify_password
from app.database.models import User
from app.database.session import get_db

router = APIRouter(prefix="/auth", tags=["auth"])


class Register(BaseModel):
    email: str = Field(min_length=3, max_length=320, pattern=r"^[^@\s]+@[^@\s]+$")
    password: str = Field(min_length=8, max_length=200)
    name: str = ""


class Login(BaseModel):
    email: str
    password: str


def _user(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "created_at": u.created_at}


@router.post("/register", status_code=201)
def register(body: Register, db: Session = Depends(get_db)):
    email = body.email.lower().strip()
    if db.query(User).filter_by(email=email).first():
        raise HTTPException(409, "email already registered")
    u = User(email=email, name=body.name or email.split("@")[0], password_hash=hash_password(body.password))
    db.add(u)
    db.commit()
    return {"token": create_token(u.id), "user": _user(u)}


@router.post("/login")
def login(body: Login, db: Session = Depends(get_db)):
    u = db.query(User).filter_by(email=body.email.lower().strip()).first()
    if not u or not verify_password(body.password, u.password_hash):
        raise HTTPException(401, "invalid email or password")
    return {"token": create_token(u.id), "user": _user(u)}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return _user(user)
