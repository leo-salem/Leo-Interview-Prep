"""Knowledge-graph repository.

Stores explicit links between questions. Links are directional - if the
YAML declares a symmetric relation we insert both directions for
simple lookup.
"""
from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import Question, RelatedQuestion, RelationKind, Topic


# Relations that we treat as symmetric (insert both directions)
_SYMMETRIC: set[RelationKind] = {RelationKind.RELATED, RelationKind.DUPLICATE}


async def upsert_link(
    session: AsyncSession,
    *,
    from_id: int,
    to_id: int,
    relation: RelationKind,
    weight: float = 1.0,
) -> None:
    if from_id == to_id:
        return  # no self-links
    existing = await session.get(RelatedQuestion, (from_id, to_id))
    if existing:
        existing.relation = relation
        existing.weight = weight
    else:
        session.add(
            RelatedQuestion(
                question_id_a=from_id,
                question_id_b=to_id,
                relation=relation,
                weight=weight,
            )
        )
    # Symmetric relations get the reverse direction too
    if relation in _SYMMETRIC:
        reverse = await session.get(RelatedQuestion, (to_id, from_id))
        if reverse is None:
            session.add(
                RelatedQuestion(
                    question_id_a=to_id,
                    question_id_b=from_id,
                    relation=relation,
                    weight=weight,
                )
            )


async def clear_links_from(session: AsyncSession, from_id: int) -> None:
    """Wipe outbound links from a question. Useful when re-loading its YAML."""
    await session.execute(
        delete(RelatedQuestion).where(RelatedQuestion.question_id_a == from_id)
    )


async def fetch_related(
    session: AsyncSession,
    question_id: int,
    *,
    relations: list[RelationKind] | None = None,
    limit: int = 8,
) -> list[tuple[Question, RelationKind, float]]:
    """Return links FROM this question (a -> b), with the target Question
    eagerly loaded along with its topic + section for breadcrumb building."""
    stmt = (
        select(RelatedQuestion)
        .where(RelatedQuestion.question_id_a == question_id)
        .order_by(RelatedQuestion.weight.desc())
        .limit(limit)
    )
    if relations:
        stmt = stmt.where(RelatedQuestion.relation.in_(relations))
    links = list((await session.execute(stmt)).scalars())

    # Hydrate target questions in a single batch query.
    # Eager-load progress as well — the template renders the status dot.
    if not links:
        return []
    target_ids = [link.question_id_b for link in links]
    qs_stmt = (
        select(Question)
        .options(
            selectinload(Question.topic).selectinload(Topic.section),
            selectinload(Question.progress),
        )
        .where(Question.id.in_(target_ids))
    )
    qs = {q.id: q for q in (await session.execute(qs_stmt)).scalars()}

    return [(qs[link.question_id_b], link.relation, link.weight)
            for link in links if link.question_id_b in qs]
