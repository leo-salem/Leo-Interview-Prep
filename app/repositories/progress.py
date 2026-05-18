from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Progress, ProgressStatus


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def get(session: AsyncSession, question_id: int) -> Progress | None:
    return await session.get(Progress, question_id)


async def mark_revealed(session: AsyncSession, question_id: int) -> Progress:
    """Called when user reveals the answer for the first time."""
    p = await get(session, question_id)
    if p is None:
        p = Progress(question_id=question_id, status=ProgressStatus.STUDYING)
        session.add(p)
    if p.first_revealed_at is None:
        p.first_revealed_at = _now()
    if p.status == ProgressStatus.NEW:
        p.status = ProgressStatus.STUDYING
    p.last_reviewed_at = _now()
    p.review_count = (p.review_count or 0) + 1
    return p


async def set_status(
    session: AsyncSession, question_id: int, status: ProgressStatus
) -> Progress:
    p = await get(session, question_id)
    if p is None:
        p = Progress(question_id=question_id, status=status)
        session.add(p)
    else:
        p.status = status
    p.last_reviewed_at = _now()
    return p


async def set_confidence(session: AsyncSession, question_id: int, confidence: int) -> Progress:
    confidence = max(0, min(5, confidence))
    p = await get(session, question_id)
    if p is None:
        p = Progress(question_id=question_id, confidence=confidence)
        session.add(p)
    else:
        p.confidence = confidence
    p.last_reviewed_at = _now()
    return p


async def counts_by_status(session: AsyncSession) -> dict[str, int]:
    stmt = select(Progress.status, func.count()).group_by(Progress.status)
    rows = (await session.execute(stmt)).all()
    return {r[0].value if hasattr(r[0], "value") else str(r[0]): r[1] for r in rows}


async def recent_reviews(session: AsyncSession, limit: int = 10):
    """Most recently reviewed questions (for the dashboard 'Recent' panel)."""
    from sqlalchemy.orm import selectinload

    from app.db.models import Question, Topic

    stmt = (
        select(Progress)
        .options(
            selectinload(Progress.question)
            .selectinload(Question.topic)
            .selectinload(Topic.section)
        )
        .where(Progress.last_reviewed_at.is_not(None))
        .order_by(Progress.last_reviewed_at.desc())
        .limit(limit)
    )
    return list((await session.execute(stmt)).scalars())


async def weak_topics(session: AsyncSession, limit: int = 10):
    """Topics where reviewed questions have the lowest average confidence."""
    from sqlalchemy import Integer

    from app.db.models import Question, Section, Topic

    stmt = (
        select(
            Topic.id, Topic.slug, Topic.name,
            Section.slug.label("section_slug"), Section.name.label("section_name"),
            func.count(Progress.question_id).label("reviewed"),
            func.coalesce(func.avg(Progress.confidence), 0).label("avg_conf"),
            func.sum(
                func.cast(Progress.status == ProgressStatus.MASTERED, Integer)
            ).label("mastered"),
        )
        .join(Question, Question.topic_id == Topic.id)
        .join(Progress, Progress.question_id == Question.id)
        .join(Section, Section.id == Topic.section_id)
        .group_by(Topic.id, Topic.slug, Topic.name, Section.slug, Section.name)
        .order_by(
            func.coalesce(func.avg(Progress.confidence), 0).asc(),
            func.count(Progress.question_id).desc(),
        )
        .limit(limit)
    )
    return [dict(r._mapping) for r in (await session.execute(stmt)).all()]


async def streak_days(session: AsyncSession) -> int:
    """Consecutive days (UTC) up to today with at least one review."""
    from datetime import datetime, timedelta, timezone

    stmt = (
        select(func.distinct(func.date(Progress.last_reviewed_at)))
        .where(Progress.last_reviewed_at.is_not(None))
        .order_by(func.date(Progress.last_reviewed_at).desc())
        .limit(60)
    )
    rows = [r[0] for r in (await session.execute(stmt)).all()]
    if not rows:
        return 0
    today = datetime.now(timezone.utc).date()
    days = set(rows)
    streak = 0
    expected = today
    while expected in days:
        streak += 1
        expected = expected - timedelta(days=1)
    return streak
