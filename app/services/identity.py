import hashlib
import os
import re
import secrets
import time
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.security import hash_password, verify_password
from app.models import AuthSession, User

TOKEN_LIFETIME_SECONDS = 24 * 60 * 60
DEMO_TOKEN_LIFETIME_SECONDS = 15 * 60
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")
DEMO_QUICK_ACCOUNTS = frozenset({"student_a", "student_b", "admin"})
DEMO_ALLOWED_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})
# Unknown usernames still pay the normal password-verification cost.
_DUMMY_PASSWORD_HASH = hash_password("unused-local-demo-placeholder")


def digest_token(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def unauthorized(message="Invalid or expired token") -> HTTPException:
    return HTTPException(status_code=401, detail=message, headers={"WWW-Authenticate": "Bearer"})


@dataclass(frozen=True)
class Identity:
    user: User
    session_id: int


def login(db: Session, username: str, password: str) -> tuple[str, User]:
    user = db.scalar(select(User).where(User.username == username))
    valid = verify_password(password, user.password_hash if user else _DUMMY_PASSWORD_HASH)
    if not valid or user is None or not user.active:
        raise unauthorized("Invalid credentials")
    token = secrets.token_urlsafe(32)
    db.add(AuthSession(user_id=user.id, token_hash=digest_token(token),
                       expires_at=int(time.time()) + TOKEN_LIFETIME_SECONDS))
    db.commit()  # Persist successfully before returning a usable token.
    return token, user


def demo_login(db: Session, account: str, client_host: str | None = None) -> tuple[str, User]:
    env_mode = os.getenv("ORDERLAB_ENV", "local-demo").strip().lower()
    if env_mode in ("prod", "production", "staging"):
        raise HTTPException(status_code=403, detail="Demo quick-login is disabled in production")
    if os.getenv("ORDERLAB_ENABLE_DEMO_LOGIN", "1").strip().lower() in ("0", "false", "no", "off"):
        raise HTTPException(status_code=403, detail="Demo quick-login is disabled")
    allow_proxy = (
        env_mode == "public-demo"
        and os.getenv("ORDERLAB_DEMO_ALLOW_PROXY", "0").strip().lower() in ("1", "true", "yes", "on")
    )
    if not allow_proxy and client_host is not None and client_host not in DEMO_ALLOWED_HOSTS:
        raise HTTPException(status_code=403, detail="Demo quick-login is restricted to localhost")
    if account not in DEMO_QUICK_ACCOUNTS:
        raise unauthorized("Invalid credentials")
    user = db.scalar(select(User).where(User.username == account))
    if user is None or not user.active:
        raise unauthorized("Invalid credentials")
    token = secrets.token_urlsafe(32)
    db.add(AuthSession(user_id=user.id, token_hash=digest_token(token),
                       expires_at=int(time.time()) + DEMO_TOKEN_LIFETIME_SECONDS))
    db.commit()
    return token, user


def authenticate(db: Session, token: str) -> Identity:
    if TOKEN_PATTERN.fullmatch(token) is None:
        raise unauthorized()
    row = db.execute(select(AuthSession, User).join(User, AuthSession.user_id == User.id).where(
        AuthSession.token_hash == digest_token(token),
        AuthSession.revoked_at.is_(None),
        AuthSession.expires_at > int(time.time()),
        User.active.is_(True),
    )).first()
    if row is None:
        raise unauthorized()
    auth_session, user = row
    return Identity(user=user, session_id=auth_session.id)


def require_role(identity: Identity, role: str) -> Identity:
    if identity.user.role != role:
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    return identity


def logout(db: Session, identity: Identity) -> None:
    db.execute(update(AuthSession).where(
        AuthSession.id == identity.session_id, AuthSession.revoked_at.is_(None),
    ).values(revoked_at=int(time.time())))
    db.commit()
