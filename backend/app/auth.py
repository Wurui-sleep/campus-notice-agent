import hashlib
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .db import get_db
from .models import LoginSession, User, now_cn
from .schemas import Credentials, LoginOut, UserOut

router = APIRouter(prefix="/auth", tags=["账号"])
passwords = PasswordHash.recommended()
bearer = HTTPBearer(auto_error=False)


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def session_for(
    auth: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> LoginSession:
    record = db.get(LoginSession, token_digest(auth.credentials)) if auth else None
    if record is None or record.expires_at <= now_cn():
        raise HTTPException(401, "请重新登录", headers={"WWW-Authenticate": "Bearer"})
    return record


def current_user(session: LoginSession = Depends(session_for)) -> User:
    return session.user


def require_admin(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(403, "仅管理员可以导入通知")
    return user


@router.post("/register", status_code=201, response_model=UserOut)
def register(data: Credentials, db: Session = Depends(get_db)):
    username = data.username.lower()
    if username == "admin":
        raise HTTPException(409, "该用户名已保留")
    user = User(username=username, password_hash=passwords.hash(data.password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "用户名已存在")
    return user


@router.post("/login")
def login(data: Credentials, db: Session = Depends(get_db)) -> LoginOut:
    user = db.scalar(select(User).where(User.username == data.username.lower()))
    if not user or not passwords.verify(data.password, user.password_hash):
        raise HTTPException(401, "用户名或密码错误")
    token = secrets.token_urlsafe(32)
    expires = now_cn().replace(microsecond=0) + timedelta(days=7)
    db.execute(delete(LoginSession).where(LoginSession.expires_at <= now_cn()))
    db.add(LoginSession(digest=token_digest(token), user_id=user.id, expires_at=expires))
    db.commit()
    return LoginOut(access_token=token, expires_at=expires, user=user)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user


@router.post("/logout", status_code=204)
def logout(session: LoginSession = Depends(session_for), db: Session = Depends(get_db)):
    db.delete(session)
    db.commit()
