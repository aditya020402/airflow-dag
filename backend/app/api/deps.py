import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from fastapi import Depends, HTTPException, Request
from jose import JWTError

from app.database import get_db
from app.models.user import User
from app.config import get_settings

settings = get_settings()
_ALGORITHM = "HS256"


async def get_db_session(db: AsyncSession = Depends(get_db)) -> AsyncSession:
    return db


def _decode_token(token: str) -> str:
    from jose import jwt
    payload = jwt.decode(token, settings.secret_key, algorithms=[_ALGORITHM])
    return payload["sub"]


async def get_current_user(
    request: Request,
    db: AsyncSession = Depends(get_db_session),
) -> User:
    """Require a valid Bearer JWT and return the matching User row."""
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
