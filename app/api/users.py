from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select

from app.api.schemas import UserRead
from app.config import Settings, get_settings
from app.db.models import User
from app.db.session import DatabaseSession

router = APIRouter(tags=["dev"])


@router.get("/dev/users", response_model=list[UserRead])
def list_users(
    session: DatabaseSession,
    settings: Annotated[Settings, Depends(get_settings)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    if settings.app_env == "production":
        raise HTTPException(status_code=404, detail="Not found")
    return session.scalars(select(User).order_by(User.id).offset(offset).limit(limit)).all()
