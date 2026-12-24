"""Accounts and login sessions. Passwords use Argon2, sessions live in Redis."""
import secrets
from dataclasses import dataclass
from typing import Annotated, Any

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Cookie, Depends, HTTPException
from redis.asyncio import Redis

from app import db
from app.config import get_settings
from app.context import RunContext, set_context

COOKIE = "apm_session"
_hasher = PasswordHasher()
_dummy_hash = _hasher.hash("unused")
_redis: Redis | None = None


def open_redis(url: str) -> Redis:
    global _redis
    _redis = Redis.from_url(url, decode_responses=True)
    return _redis


def redis() -> Redis:
    assert _redis is not None, "redis is not open"
    return _redis


@dataclass(frozen=True)
class User:
    id: str
    username: str
    session_id: str


async def register(username: str, password: str) -> bool:
    count = await db.execute(
        "INSERT INTO users (username, password_hash) VALUES (%s, %s) ON CONFLICT DO NOTHING",
        username.lower(), _hasher.hash(password),
    )
    return count == 1


async def login(username: str, password: str) -> str:
    """Return the secret session token, or raise 401/429."""
    attempts = f"login:{username.lower()}"
    if await redis().incr(attempts) > 10:
        raise HTTPException(429, "Too many attempts. Try again in 5 minutes.")
    await redis().expire(attempts, 300)
    row = await db.fetch_one("SELECT id, username, password_hash FROM users WHERE username = %s", username.lower())
    try:
        # Unknown users are checked against a dummy hash so both cases take the same time.
        _hasher.verify(row["password_hash"] if row else _dummy_hash, password)
    except VerifyMismatchError:
        row = None
    if not row:
        raise HTTPException(401, "Wrong username or password.")
    await redis().delete(attempts)
    token, session_id = secrets.token_urlsafe(32), secrets.token_hex(8)
    key = f"session:{token}"
    await redis().hset(key, mapping={"user_id": str(row["id"]), "username": row["username"], "session_id": session_id})
    await redis().expire(key, get_settings().session_hours * 3600)
    return token


async def logout(token: str) -> None:
    await redis().delete(f"session:{token}")


async def current_user(apm_session: Annotated[str | None, Cookie()] = None) -> User:
    data: dict[Any, Any] = await redis().hgetall(f"session:{apm_session}") if apm_session else {}
    if not data:
        raise HTTPException(401, "Please log in.")
    user = User(id=data["user_id"], username=data["username"], session_id=data["session_id"])
    set_context(RunContext(user_id=user.id, session_id=user.session_id))
    return user


CurrentUser = Annotated[User, Depends(current_user)]
