from __future__ import annotations

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import (
    Bookmark,
    Difficulty,
    Note,
    Progress,
    ProgressStatus,
    Question,
    Section,
    Topic,
)


async def get_by_id(session: AsyncSession, qid: int) -> Question | None:
    stmt = (
        select(Question)
        .options(
            selectinload(Question.answer),
            selectinload(Question.progress),
            selectinload(Question.bookmark),
            selectinload(Question.note),
            selectinload(Question.topic).selectinload(Topic.section),
        )
        .where(Question.id == qid)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_by_topic_and_slug(
    session: AsyncSession, topic_id: int, slug: str
) -> Question | None:
    stmt = (
        select(Question)
        .options(selectinload(Question.answer))
        .where(Question.topic_id == topic_id, Question.slug == slug)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def find_other_topic_with_slug(
    session: AsyncSession, slug: str, exclude_topic_id: int
) -> int | None:
    """Return the topic_id of any other topic that already owns a
    question with this slug, or None. Used by the loader to surface
    cross-topic slug collisions (the #1 source of accidental dedup
    confusion)."""
    stmt = (
        select(Question.topic_id)
        .where(Question.slug == slug, Question.topic_id != exclude_topic_id)
        .limit(1)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def search(
    session: AsyncSession,
    *,
    section_slug: str | None = None,
    topic_id: int | None = None,
    difficulty: Difficulty | None = None,
    company: str | None = None,
    tag: str | None = None,
    status: ProgressStatus | None = None,
    bookmarked_only: bool = False,
    query: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> list[Question]:
    stmt = (
        select(Question)
        .options(
            selectinload(Question.topic).selectinload(Topic.section),
            selectinload(Question.progress),
            selectinload(Question.bookmark),
        )
    )

    conditions = []
    if section_slug is not None:
        stmt = stmt.join(Topic, Question.topic_id == Topic.id).join(
            Section, Topic.section_id == Section.id
        )
        conditions.append(Section.slug == section_slug)
    if topic_id is not None:
        conditions.append(Question.topic_id == topic_id)
    if difficulty is not None:
        conditions.append(Question.difficulty == difficulty)
    if company:
        # JSON containment (@>) — uses the JSON index, not a text LIKE scan
        conditions.append(Question.companies.contains([company.lower()]))
    if tag:
        conditions.append(Question.tags.contains([tag.lower()]))
    if query:
        from app.services.dedup import normalize_title

        needle = normalize_title(query)
        like = f"%{query.lower()}%"
        # Trigram fuzzy match on normalized title (uses gin_trgm_ops index),
        # plus title/body LIKE fallback so body-word searches still hit.
        trgm_match = Question.title_normalized.op("%")(needle) if needle else None
        match_clauses = [
            func.lower(Question.title).like(like),
            func.lower(Question.body).like(like),
        ]
        if trgm_match is not None:
            match_clauses.insert(0, trgm_match)
        conditions.append(or_(*match_clauses))
        # Order trigram matches first (high to low similarity), then fall
        # through to default sort order applied below.
        if needle:
            stmt = stmt.order_by(
                func.similarity(Question.title_normalized, needle).desc()
            )

    if status is not None or bookmarked_only:
        if status is not None:
            if status == ProgressStatus.NEW:
                # NEW = no progress row OR status=new
                stmt = stmt.outerjoin(Progress, Progress.question_id == Question.id)
                conditions.append(
                    or_(Progress.question_id.is_(None), Progress.status == ProgressStatus.NEW)
                )
            else:
                stmt = stmt.join(Progress, Progress.question_id == Question.id)
                conditions.append(Progress.status == status)
        if bookmarked_only:
            stmt = stmt.join(Bookmark, Bookmark.question_id == Question.id)

    if conditions:
        stmt = stmt.where(and_(*conditions))

    stmt = stmt.order_by(Question.sort_order, Question.id).limit(limit).offset(offset)
    return list((await session.execute(stmt)).scalars().unique())


async def upsert(
    session: AsyncSession,
    *,
    topic_id: int,
    slug: str,
    title: str,
    body: str | None,
    difficulty: Difficulty,
    tags: list[str],
    follow_ups: list[str],
    companies: list[str],
    source_repo: str | None,
    source_url: str | None,
    source_section: str | None,
    sort_order: int = 100,
    frequency: "Frequency | None" = None,
    quality_score: float = 50.0,
    clarity_score: float = 50.0,
    interview_relevance: float = 50.0,
) -> Question:
    from app.db.models import Frequency as _Freq
    from app.services.dedup import normalize_title, title_hash

    freq = frequency if frequency is not None else _Freq.MEDIUM
    norm = normalize_title(title)
    thash = title_hash(title)

    existing = await get_by_topic_and_slug(session, topic_id, slug)
    if existing:
        existing.title = title
        existing.body = body
        existing.difficulty = difficulty
        existing.tags = tags
        existing.follow_ups = follow_ups
        existing.companies = companies
        existing.source_repo = source_repo
        existing.source_url = source_url
        existing.source_section = source_section
        existing.frequency = freq
        existing.quality_score = quality_score
        existing.clarity_score = clarity_score
        existing.interview_relevance = interview_relevance
        existing.title_normalized = norm
        existing.title_hash = thash
        existing.sort_order = sort_order
        return existing
    obj = Question(
        topic_id=topic_id,
        slug=slug,
        title=title,
        body=body,
        difficulty=difficulty,
        tags=tags,
        follow_ups=follow_ups,
        companies=companies,
        source_repo=source_repo,
        source_url=source_url,
        source_section=source_section,
        sort_order=sort_order,
        frequency=freq,
        quality_score=quality_score,
        clarity_score=clarity_score,
        interview_relevance=interview_relevance,
        title_normalized=norm,
        title_hash=thash,
    )
    session.add(obj)
    await session.flush()
    return obj
