from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.schemas import NewsRead
from app.db.models import News
from app.db.session import DatabaseSession

router = APIRouter(tags=["news"])


@router.get("/news", response_model=list[NewsRead])
def list_news(
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    query = (
        select(News).order_by(News.published_at.desc(), News.id.desc()).offset(offset).limit(limit)
    )
    return session.scalars(query).all()
