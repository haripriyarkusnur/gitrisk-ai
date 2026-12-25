from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from backend.app.api.deps import Admin, CurrentUser, Db, audit
from backend.app.core.config import get_settings
from backend.app.core.security import DUMMY_HASH, SESSION_COOKIE, SESSION_SECONDS, hash_password, password_mark, sign, verify_password
from backend.app.models import Organization, User
from backend.app.schemas.api import LoginIn, SignupIn, UserEdit, UserIn, UserOut

router = APIRouter(prefix="/api", tags=["auth"])
_failures: dict[str, deque] = defaultdict(deque)  # per process; put a shared limiter in front when scaling out
LIMIT, ACCOUNT_LIMIT, PERIOD = 10, 50, 300  # per address and account, then per account from any address
_signups: deque = deque()
SIGNUP_LIMIT = 30  # attempts per period from everyone together, since a client can forge its address


def user_out(user: User) -> UserOut:
    return UserOut(id=user.id, email=user.email, name=user.name, role=user.role, organization=user.organization.name)


@router.post("/auth/login")
def login(body: LoginIn, request: Request, response: Response, db: Db) -> UserOut:
    email = body.email.strip().lower()
    if len(_failures) > 10_000:
        _failures.clear()
    # A client can forge its address through some proxies, so the account has its own, higher limit.
    recent = _failures[f"{email}|{request.client.host if request.client else ''}"]
    account = _failures[email]
    for attempts in (recent, account):
        while attempts and attempts[0] < time.monotonic() - PERIOD:
            attempts.popleft()
    if len(recent) >= LIMIT or len(account) >= ACCOUNT_LIMIT:
        raise HTTPException(429, "Too many failed attempts. Try again in a few minutes.")
    user = db.scalar(select(User).where(User.email == email))
    if not verify_password(body.password, user.password_hash if user else DUMMY_HASH) or user is None:
        recent.append(time.monotonic())
        account.append(time.monotonic())
        raise HTTPException(401, "The email or password is incorrect")
    recent.clear()
    _start_session(response, user)
    return user_out(user)


def _start_session(response: Response, user: User) -> None:
    claims = {"uid": user.id, "pw": password_mark(user.password_hash)}
    response.set_cookie(
        SESSION_COOKIE, sign("session", claims, SESSION_SECONDS), max_age=SESSION_SECONDS, httponly=True,
        samesite="lax", secure=get_settings().environment == "production",
    )


def _signup_open(db: Db) -> bool:
    settings = get_settings()
    if settings.open_signup is not None:
        return settings.open_signup
    return settings.environment == "development" or db.scalar(select(User.id).limit(1)) is None


@router.get("/auth/options")
def options(db: Db) -> dict:
    return {"signup": _signup_open(db)}


@router.post("/auth/signup", status_code=201)
def signup(body: SignupIn, response: Response, db: Db) -> UserOut:
    """Create a company and its first admin, and sign them in."""
    if not _signup_open(db):
        raise HTTPException(403, "New companies cannot be created on this server. Ask your admin to add you.")
    while _signups and _signups[0] < time.monotonic() - PERIOD:
        _signups.popleft()
    if len(_signups) >= SIGNUP_LIMIT:
        raise HTTPException(429, "Too many attempts. Try again in a few minutes.")
    _signups.append(time.monotonic())
    email = body.email.strip().lower()
    taken = HTTPException(409, "That email address already has an account. Sign in, or use another address.")
    if db.scalar(select(User.id).where(User.email == email)):
        raise taken
    organization = Organization(name=body.organization.strip())
    db.add(organization)
    db.flush()
    user = User(org_id=organization.id, email=email, name=body.name.strip(), role="admin", password_hash=hash_password(body.password))
    db.add(user)
    audit(db, organization.id, email, "organization.created", name=organization.name)
    try:
        db.commit()
    except IntegrityError as exc:
        raise taken from exc
    db.refresh(user)
    _start_session(response, user)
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


def _member(db: Db, admin: User, user_id: int) -> tuple[User, bool]:
    """A member of the admin's company, and whether they are its only admin. Locks the admins, so two edits cannot remove both."""
    admins = db.scalars(select(User.id).where(User.org_id == admin.org_id, User.role == "admin").order_by(User.id).with_for_update()).all()
    member = db.scalar(select(User).where(User.id == user_id, User.org_id == admin.org_id))
    if member is None:
        raise HTTPException(404, "Member not found")
    return member, list(admins) == [member.id]


@router.patch("/users/{user_id}")
def update_user(user_id: int, body: UserEdit, user: Admin, response: Response, db: Db) -> UserOut:
    member, only_admin = _member(db, user, user_id)
    if only_admin and body.role not in {None, "admin"}:
        raise HTTPException(409, "A company needs at least one admin. Make someone else an admin first.")
    before = member.email
    if body.email is not None:
        email = body.email.strip().lower()
        if db.scalar(select(User.id).where(User.email == email, User.id != member.id)):
            raise HTTPException(409, "That email address cannot be used")
        member.email = email
    if body.name is not None:
        member.name = body.name.strip()
    if body.role is not None:
        member.role = body.role
    if body.password is not None:
        member.password_hash = hash_password(body.password)  # also ends the member's sessions
    changed = sorted(body.model_dump(exclude_none=True))
    audit(db, user.org_id, user.email, "user.updated", email=before, changed=changed)
    try:
        db.commit()
    except IntegrityError as exc:
        raise HTTPException(409, "That email address cannot be used") from exc
    if member.id == user.id:
        _start_session(response, member)
    return user_out(member)


@router.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: int, user: Admin, db: Db) -> None:
    member, _ = _member(db, user, user_id)
    if member.id == user.id:
        raise HTTPException(409, "You cannot delete your own account")
    db.delete(member)
    audit(db, user.org_id, user.email, "user.deleted", email=member.email)
    db.commit()
