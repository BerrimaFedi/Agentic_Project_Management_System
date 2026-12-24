"""Register, log in, log out."""
from typing import Annotated

from fastapi import APIRouter, Cookie, HTTPException, Response
from pydantic import BaseModel, Field

from app import auth
from app.config import get_settings

router = APIRouter(prefix="/api")


class Credentials(BaseModel):
    username: str = Field(pattern=r"^[A-Za-z0-9_.-]{3,30}$")
    password: str = Field(min_length=8, max_length=128)


@router.post("/register", status_code=201)
async def register(body: Credentials, response: Response) -> dict[str, str]:
    if not await auth.register(body.username, body.password):
        raise HTTPException(409, "This username is already taken.")
    return await login(body, response)


@router.post("/login")
async def login(body: Credentials, response: Response) -> dict[str, str]:
    token = await auth.login(body.username, body.password)
    s = get_settings()
    response.set_cookie(auth.COOKIE, token, max_age=s.session_hours * 3600, httponly=True, samesite="strict",
                        secure=s.cookie_secure)
    return {"username": body.username.lower()}


@router.post("/logout", status_code=204)
async def logout(response: Response, user: auth.CurrentUser,
                 apm_session: Annotated[str | None, Cookie()] = None) -> None:
    await auth.logout(apm_session or "")
    response.delete_cookie(auth.COOKIE)


@router.get("/me")
async def me(user: auth.CurrentUser) -> dict[str, str]:
    return {"username": user.username}
