from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import func, select

from backend.app.api.deps import Admin, CurrentUser, Db, audit
from backend.app.core.config import get_settings
from backend.app.core.security import DUMMY_HASH, SESSION_COOKIE, SESSION_SECONDS, hash_password, sign, verify_password
from backend.app.models import User
from backend.app.schemas.api import LoginIn, UserIn, UserOut

router = APIRouter(prefix="/api", tags=["auth"])
_failures: dict[str, deque] = defaultdict(deque)  # per process; put a shared limiter in front when scaling out
LIMIT, PERIOD = 10, 300


def user_out(user: User) -> UserOut:
    return UserOut(id=user.id, email=user.email, name=user.name, role=user.role, organization=user.organization.name)


@router.post("/auth/login")
def login(body: LoginIn, request: Request, response: Response, db: Db) -> UserOut:
    email = body.email.strip().lower()
    if len(_failures) > 10_000:
        _failures.clear()
    recent = _failures[f"{email}|{request.client.host if request.client else ''}"]
    while recent and recent[0] < time.monotonic() - PERIOD:
        recent.popleft()
    if len(recent) >= LIMIT:
        raise HTTPException(429, "Too many failed attempts. Try again in a few minutes.")
    user = db.scalar(select(User).where(User.email == email))
    if not verify_password(body.password, user.password_hash if user else DUMMY_HASH) or user is None:
        recent.append(time.monotonic())
        raise HTTPException(401, "The email or password is incorrect")
    recent.clear()
    response.set_cookie(
        SESSION_COOKIE, sign("session", {"uid": user.id}, SESSION_SECONDS), max_age=SESSION_SECONDS, httponly=True,
        samesite="lax", secure=get_settings().environment == "production",
    )
    return user_out(user)


@router.post("/auth/logout", status_code=204)
def logout(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE)


@router.get("/me")
def me(user: CurrentUser) -> UserOut:
    return user_out(user)


@router.get("/users")
def list_users(user: Admin, db: Db) -> list[UserOut]:
    return [user_out(u) for u in db.scalars(select(User).where(User.org_id == user.org_id).order_by(User.name))]


@router.post("/users", status_code=201)
def create_user(body: UserIn, user: Admin, db: Db) -> UserOut:
    email = body.email.strip().lower()
    if db.scalar(select(func.count()).select_from(User).where(User.email == email)):
        raise HTTPException(409, "That email address cannot be added")
    created = User(org_id=user.org_id, email=email, name=body.name, role=body.role, password_hash=hash_password(body.password))
    db.add(created)
    audit(db, user.org_id, user.email, "user.created", email=email, role=body.role)
    db.commit()
    db.refresh(created)
    return user_out(created)
