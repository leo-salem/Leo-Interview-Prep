from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import (
    AttemptRating,
    Difficulty,
    MockAttempt,
    MockMode,
    MockSession,
    Question,
    Section,
    Topic,
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def create_session(
    session: AsyncSession,
    *,
    mode: MockMode,
    filters: dict,
    target_count: int,
    duration_seconds: int | None,
) -> MockSession:
    obj = MockSession(
        mode=mode,
        filters=filters,
        target_count=target_count,
        duration_seconds=duration_seconds,
    )
    session.add(obj)
    await session.flush()
    return obj


async def get_session(session: AsyncSession, session_id: int) -> MockSession | None:
    stmt = (
        select(MockSession)
        .options(selectinload(MockSession.attempts))
        .where(MockSession.id == session_id)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def pick_questions(
    session: AsyncSession,
    *,
    section_slug: str | None,
    difficulty: Difficulty | None,
    company: str | None,
    target_count: int,
) -> list[Question]:
    """Random selection bounded by filters."""
    from sqlalchemy import String, func

    stmt = (
        select(Question)
        .options(selectinload(Question.topic).selectinload(Topic.section))
    )
    if section_slug:
        stmt = (
            stmt.join(Topic, Question.topic_id == Topic.id)
            .join(Section, Topic.section_id == Section.id)
            .where(Section.slug == section_slug)
        )
    if difficulty is not None:
        stmt = stmt.where(Question.difficulty == difficulty)
    if company:
        stmt = stmt.where(
            func.lower(func.cast(Question.companies, String)).like(f"%{company.lower()}%")
        )
    stmt = stmt.order_by(func.random()).limit(target_count)
    return list((await session.execute(stmt)).scalars().unique())


async def add_attempt(
    session: AsyncSession,
    *,
    session_id: int,
    question_id: int,
) -> MockAttempt:
    """Record that we presented this question (called when nav lands on it)."""
    attempt = MockAttempt(session_id=session_id, question_id=question_id)
    session.add(attempt)
    await session.flush()
    return attempt


async def rate_attempt(
    session: AsyncSession,
    *,
    attempt_id: int,
    rating: AttemptRating,
    confidence: int | None = None,
) -> MockAttempt | None:
    attempt = await session.get(MockAttempt, attempt_id)
    if attempt is None:
        return None
    attempt.self_rating = rating
    attempt.confidence = confidence
    attempt.answered_at = _now()
    if attempt.presented_at:
        delta = (attempt.answered_at - attempt.presented_at).total_seconds()
        attempt.seconds_taken = max(0.0, delta)
    return attempt


async def finish_session(session: AsyncSession, session_id: int) -> MockSession | None:
    sess = await session.get(MockSession, session_id)
    if sess is None:
        return None
    if sess.finished_at is None:
        sess.finished_at = _now()
    return sess


async def list_recent_sessions(session: AsyncSession, limit: int = 20) -> list[MockSession]:
    stmt = (
        select(MockSession)
        .options(selectinload(MockSession.attempts))
        .order_by(MockSession.started_at.desc())
        .limit(limit)
    )
    return list((await session.execute(stmt)).scalars())
