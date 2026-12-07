from datetime import datetime, timedelta, timezone
import hashlib
import secrets
import uuid
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from pwdlib import PasswordHash
from sqlalchemy.orm import Session
from .config import settings
from .db import get_db
from .models import User, UserSession

passwords = PasswordHash.recommended()
oauth = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")

def hash_password(value: str) -> str:
    return passwords.hash(value)
def verify_password(value: str, hashed: str) -> bool:
    return passwords.verify(value, hashed)
def token_for(user: User) -> str:
    payload = {"sub": str(user.id), "exp": datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_minutes)}
    return jwt.encode(payload, settings.secret_key, algorithm="HS256")
def current_user(token: str = Depends(oauth), db: Session = Depends(get_db)) -> User:
    try:
        uid = uuid.UUID(jwt.decode(token, settings.secret_key, algorithms=["HS256"])["sub"])
    except Exception:
        raise HTTPException(401, "Invalid or expired session", headers={"WWW-Authenticate": "Bearer"})
    user = db.get(User, uid)
    if not user or user.status != "active":
        raise HTTPException(401, "Account not found")
    return user

def hash_refresh_token(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def create_refresh_session(db: Session, user: User) -> str:
    value = secrets.token_urlsafe(48)
    session = UserSession(user_id=user.id, refresh_token_hash=hash_refresh_token(value),
                          expires_at=datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_days))
    db.add(session); db.commit()
    return value

def rotate_refresh_session(db: Session, value: str) -> tuple[User, str] | None:
    session = db.query(UserSession).filter_by(refresh_token_hash=hash_refresh_token(value), revoked_at=None).first()
    if not session:
        return None
    expires = session.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires <= datetime.now(timezone.utc):
        session.revoked_at = datetime.now(timezone.utc); db.commit(); return None
    user = db.get(User, session.user_id)
    if not user or user.status != "active":
        session.revoked_at = datetime.now(timezone.utc); db.commit(); return None
    session.revoked_at = datetime.now(timezone.utc)
    next_token = create_refresh_session(db, user)
    return user, next_token

def revoke_refresh_session(db: Session, value: str | None) -> None:
    if not value:
        return
    session = db.query(UserSession).filter_by(refresh_token_hash=hash_refresh_token(value), revoked_at=None).first()
    if session:
        session.revoked_at = datetime.now(timezone.utc); db.commit()

def require_admin(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(403, "Administrator access required")
    return user

def require_moderator(user: User = Depends(current_user)) -> User:
    if user.role not in {"admin", "moderator"}:
        raise HTTPException(403, "Moderator access required")
    return user
