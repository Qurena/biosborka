"""Allowlisted wire responses, separate from private pipeline snapshots."""

from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, HttpUrl

from app.ml.generation import validate_draft

DISCLAIMER = "Аналитика не является инвестиционной рекомендацией."


class WireModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Analysis(WireModel):
    source_quote: str
    why_relevant: str
    risks: list[str]
    opportunities: list[str]
    checks: list[str]


class NewsItem(WireModel):
    news_id: UUID
    rank: int = Field(ge=1, le=5)
    title: str
    source: str
    url: HttpUrl
    published_at: AwareDatetime
    analysis: Analysis | None


class DigestResponse(WireModel):
    schema_version: Literal["ml.delivery.v1"] = "ml.delivery.v1"
    company_id: str
    recipient_role: Literal["CEO", "CFO", "OWNER"]
    generated_at: AwareDatetime
    status: Literal["ready", "no_supported_cards", "no_candidates", "retrieval_only"]
    items: list[NewsItem] = Field(max_length=5)
    ai_generated: bool
    bank_position: Literal[None] = None
    bank_position_status: Literal["unavailable"] = "unavailable"
    disclaimer: str = DISCLAIMER


class Citation(WireModel):
    news_id: UUID
    source_quote: str = Field(min_length=1)


class FollowupResponse(WireModel):
    schema_version: Literal["ml.followup.v1"] = "ml.followup.v1"
    company_id: str
    recipient_role: Literal["CEO", "CFO", "OWNER"]
    status: Literal["answered", "insufficient_context"]
    answer: str = Field(min_length=1)
    citations: list[Citation]
    ai_generated: Literal[True] = True
    bank_position: Literal[None] = None
    bank_position_status: Literal["unavailable"] = "unavailable"
    disclaimer: str = DISCLAIMER


def digest_response(result) -> DigestResponse:
    """Validate a completed snapshot; never forward arbitrary profile/model keys."""
    profile, retrieval, news = result["profile"], result["retrieval"], result["news"]
    selected = retrieval["items"]
    ids = [row["news_id"] for row in selected]
    if len(ids) != len(set(ids)) or len(ids) > 5:
        raise ValueError("Invalid Top-5 references")
    sources = {row["id"]: row for row in news}
    digest = result.get("digest")
    cards = {}
    if digest is not None:
        if (
            digest["profile_hash"] != profile["profile_hash"]
            or digest["recipient_role"] != profile["recipient_role"]
        ):
            raise ValueError("Digest belongs to another profile or role")
        if digest["generation_status"] not in {"completed", "skipped_no_candidates"}:
            raise ValueError("Digest is not complete")
        checked = validate_draft({"cards": digest["cards"]}, profile, retrieval, news)
        cards = {card["news_id"]: card for card in checked["cards"]}
    status = (
        "retrieval_only"
        if digest is None
        else "no_candidates"
        if not selected
        else "ready"
        if cards
        else "no_supported_cards"
    )
    items = []
    for rank, news_id in enumerate(ids, 1):
        source = sources[news_id]
        card = cards.get(news_id)
        items.append(
            NewsItem(
                news_id=news_id,
                rank=rank,
                **{key: source[key] for key in ("title", "source", "url", "published_at")},
                analysis=(
                    Analysis(**{key: card[key] for key in Analysis.model_fields}) if card else None
                ),
            )
        )
    return DigestResponse(
        company_id=profile["selected_company_id"],
        recipient_role=profile["recipient_role"],
        generated_at=result["generated_at"],
        status=status,
        items=items,
        ai_generated=bool(cards),
    )
