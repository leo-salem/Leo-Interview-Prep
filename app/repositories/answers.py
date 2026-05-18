from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Answer


async def get_for_question(session: AsyncSession, question_id: int) -> Answer | None:
    stmt = select(Answer).where(Answer.question_id == question_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def upsert(
    session: AsyncSession,
    *,
    question_id: int,
    hint: str | None,
    brief: str,
    deep: str | None,
    code_snippets: list[dict],
    diagram: str | None,
    common_mistakes: str | None = None,
    real_world_examples: str | None = None,
    tradeoffs: str | None = None,
    related_concepts: list[str] | None = None,
) -> Answer:
    rc = list(related_concepts or [])
    existing = await get_for_question(session, question_id)
    if existing:
        existing.hint = hint
        existing.brief = brief
        existing.deep = deep
        existing.code_snippets = code_snippets
        existing.diagram = diagram
        existing.common_mistakes = common_mistakes
        existing.real_world_examples = real_world_examples
        existing.tradeoffs = tradeoffs
        existing.related_concepts = rc
        return existing
    obj = Answer(
        question_id=question_id,
        hint=hint,
        brief=brief,
        deep=deep,
        code_snippets=code_snippets,
        diagram=diagram,
        common_mistakes=common_mistakes,
        real_world_examples=real_world_examples,
        tradeoffs=tradeoffs,
        related_concepts=rc,
    )
    session.add(obj)
    await session.flush()
    return obj
