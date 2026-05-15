"""
GitHub OAuth — profile-only authentication.

  GET  /auth/github            → redirect to GitHub OAuth consent
  GET  /auth/github/callback   → exchange code, upsert user, issue JWT, redirect to frontend
  GET  /auth/me                → return current user (requires Bearer token)
  POST /auth/logout            → client-side only (token lives in localStorage)
"""
import uuid
import httpx
import structlog
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from jose import jwt, JWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db_session
from app.config import get_settings
from app.models.user import User

router = APIRouter(prefix="/auth", tags=["auth"])
logger = structlog.get_logger()
settings = get_settings()

_ALGORITHM = "HS256"
_TOKEN_DAYS = 30


def _make_token(user_id: str) -> str:
    exp = datetime.now(timezone.utc) + timedelta(days=_TOKEN_DAYS)
    return jwt.encode({"sub": user_id, "exp": exp}, settings.secret_key, algorithm=_ALGORITHM)


def _decode_token(token: str) -> str:
    payload = jwt.decode(token, settings.secret_key, algorithms=[_ALGORITHM])
    return payload["sub"]


async def _get_user_from_request(request: Request, db: AsyncSession) -> User:
    auth = request.headers.get("Authorization", "")
    token = auth.removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        user_id = _decode_token(token)
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    result = await db.execute(select(User).where(User.id == uuid.UUID(user_id)))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return user


@router.get("/github")
async def github_login():
    """Redirect browser to GitHub OAuth consent screen."""
    if not settings.github_client_id:
        raise HTTPException(status_code=503, detail="GitHub OAuth not configured")
    url = (
        "https://github.com/login/oauth/authorize"
        f"?client_id={settings.github_client_id}"
        "&scope=read:user"
    )
    return RedirectResponse(url)


@router.get("/github/callback")
async def github_callback(code: str, db: AsyncSession = Depends(get_db_session)):
    """Handle GitHub OAuth callback: exchange code → fetch profile → upsert user → JWT redirect."""
    error_redirect = f"{settings.frontend_url}/login?error=oauth_failed"

    async with httpx.AsyncClient(timeout=15) as client:
        # Exchange code for access token
        token_resp = await client.post(
            "https://github.com/login/oauth/access_token",
            json={
                "client_id": settings.github_client_id,
                "client_secret": settings.github_client_secret,
                "code": code,
            },
            headers={"Accept": "application/json"},
        )
        token_data = token_resp.json()
        access_token = token_data.get("access_token")
        if not access_token:
            logger.warning("github_oauth_no_token", response=token_data)
            return RedirectResponse(error_redirect)

        # Fetch GitHub user profile
        profile_resp = await client.get(
            "https://api.github.com/user",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/vnd.github+json",
            },
        )
        if profile_resp.status_code != 200:
            logger.warning("github_profile_fetch_failed", status=profile_resp.status_code)
            return RedirectResponse(error_redirect)
        profile = profile_resp.json()

    github_id: int = profile["id"]
    username: str = profile["login"]
    display_name: str = profile.get("name") or username
    avatar_url: str = profile.get("avatar_url") or ""
    email: str | None = profile.get("email")

    # Upsert user record
    result = await db.execute(select(User).where(User.github_id == github_id))
    user = result.scalar_one_or_none()
    if user:
        user.username = username
        user.display_name = display_name
        user.avatar_url = avatar_url
        user.email = email
    else:
        user = User(
            github_id=github_id,
            username=username,
            display_name=display_name,
            avatar_url=avatar_url,
            email=email,
        )
        db.add(user)
    await db.commit()
    await db.refresh(user)

    token = _make_token(str(user.id))
    logger.info("github_login_success", username=username)
    return RedirectResponse(f"{settings.frontend_url}/auth/callback?token={token}")


@router.get("/me")
async def get_me(request: Request, db: AsyncSession = Depends(get_db_session)):
    """Return the authenticated user's profile."""
    user = await _get_user_from_request(request, db)
    return {
        "id": str(user.id),
        "username": user.username,
        "display_name": user.display_name,
        "avatar_url": user.avatar_url,
        "email": user.email,
    }


@router.post("/logout", status_code=200)
async def logout():
    """Token is stored client-side; just confirm logout."""
    return {"status": "logged_out"}
