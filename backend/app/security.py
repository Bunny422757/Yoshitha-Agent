import hashlib
import json
import re
import secrets
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request
from redis.exceptions import RedisError
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import set_tenant
from app.models import AuditLog, Organization, User

PASSWORD_HASHER = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)
COOKIE = "yoshitha_session"
TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{43}$")


def verify_password(encoded: str, password: str) -> bool:
    try:
        return PASSWORD_HASHER.verify(encoded, password)
    except (VerificationError, InvalidHashError):
        return False


async def database(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.sessions() as session:
        yield session


DB = Annotated[AsyncSession, Depends(database)]


@dataclass(frozen=True)
class Principal:
    user_id: UUID
    organization_id: UUID
    organization_name: str
    role: str


def unauthorized() -> HTTPException:
    return HTTPException(401, "Sign-in required or credentials invalid")


def session_key(namespace: str, token: str) -> str:
    digest = hashlib.sha256(token.encode()).hexdigest()
    return f"{namespace}:session:{digest}"


async def create_session(request: Request, user: User) -> str:
    settings = request.app.state.settings
    token = secrets.token_urlsafe(32)
    await request.app.state.redis.set(
        session_key(settings.redis_namespace, token),
        json.dumps([str(user.organization_id), str(user.id)]), ex=settings.session_seconds,
    )
    return token


async def revoke_session(request: Request) -> None:
    token = request.cookies.get(COOKIE, "")
    if TOKEN_PATTERN.fullmatch(token):
        await request.app.state.redis.delete(session_key(request.app.state.settings.redis_namespace, token))


async def current_principal(request: Request, db: DB) -> Principal:
    token = request.cookies.get(COOKIE, "")
    if not TOKEN_PATTERN.fullmatch(token):
        raise unauthorized()
    data = await request.app.state.redis.get(session_key(request.app.state.settings.redis_namespace, token))
    if not data:
        raise unauthorized()
    try:
        organization_id, user_id = (UUID(value) for value in json.loads(data))
    except (ValueError, TypeError):
        raise unauthorized() from None
    await set_tenant(db, organization_id)
    row = (await db.execute(
        select(User, Organization.name).join(Organization, Organization.id == User.organization_id)
        .where(User.id == user_id, User.organization_id == organization_id, User.active.is_(True))
    )).one_or_none()
    if row is None:
        raise unauthorized()
    user, org_name = row
    return Principal(user.id, user.organization_id, org_name, user.role)


CurrentUser = Annotated[Principal, Depends(current_principal)]


async def admin_only(principal: CurrentUser) -> Principal:
    if principal.role != "admin":
        raise HTTPException(403, "Administrator access required")
    return principal


Admin = Annotated[Principal, Depends(admin_only)]


async def require_origin(request: Request) -> None:
    if request.headers.get("origin") not in request.app.state.settings.allowed_origins:
        raise HTTPException(403, "Origin not allowed")


async def check_login_limit(request: Request, organization: str, email: str) -> None:
    settings = request.app.state.settings
    host = request.client.host if request.client else "unknown"
    identities = (f"host:{host}", f"account:{organization}:{email}")
    keys = [
        f"{settings.redis_namespace}:login:{hashlib.sha256(identity.encode()).hexdigest()}"
        for identity in identities
    ]
    try:
        async with request.app.state.redis.pipeline(transaction=True) as batch:
            for key in keys:
                batch.incr(key).expire(key, settings.login_window_seconds, nx=True)
            host_count, _, account_count, _ = await batch.execute()
    except RedisError:
        raise HTTPException(503, "Sign-in temporarily unavailable") from None
    if max(host_count, account_count) > settings.login_attempts:
        raise HTTPException(429, "Too many sign-in attempts", {"Retry-After": str(settings.login_window_seconds)})


async def audit(db: AsyncSession, organization_id: UUID, user_id: UUID | None, action: str,
                subject_id: UUID | None = None) -> None:
    await db.execute(insert(AuditLog).inline().values(
        organization_id=organization_id, actor_id=user_id, action=action, subject_id=subject_id,
    ))
