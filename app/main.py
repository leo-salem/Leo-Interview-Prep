from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import SessionDep
from app.api.routes.question_actions import router as question_actions_router
from app.db.models import (
    AttemptRating,
    Bookmark,
    Difficulty,
    MockMode,
    Progress,
    ProgressStatus,
    Question,
    Section,
    Topic,
)
from app.logging_setup import configure_logging, get_logger
from app.repositories import mock as mock_repo
from app.repositories import progress as progress_repo
from app.repositories import questions as questions_repo
from app.repositories import related as related_repo
from app.repositories import sections as sections_repo
from app.repositories import topics as topics_repo
from app.utils.markdown import render as md_render

log = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    log.info("startup")
    yield
    log.info("shutdown")


app = FastAPI(title="Interview Prep", lifespan=lifespan)

TEMPLATES_DIR = Path(__file__).parent / "dashboard" / "templates"
STATIC_DIR = Path(__file__).parent / "dashboard" / "static"
TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)
STATIC_DIR.mkdir(parents=True, exist_ok=True)
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

app.include_router(question_actions_router)


# ============================================================
# HEALTH
# ============================================================

@app.get("/health")
async def health():
    return {"status": "ok"}


# ============================================================
# HOME (sections grid)
# ============================================================

@app.get("/", response_class=HTMLResponse)
async def home(request: Request, session: AsyncSession = SessionDep):
    sections = await sections_repo.list_all(session)

    topic_counts = dict(
        (await session.execute(
            select(Topic.section_id, func.count(Topic.id)).group_by(Topic.section_id)
        )).all()
    )
    question_counts = dict(
        (await session.execute(
            select(Topic.section_id, func.count(Question.id))
            .join(Question, Question.topic_id == Topic.id)
            .group_by(Topic.section_id)
        )).all()
    )
    mastered_counts = dict(
        (await session.execute(
            select(Topic.section_id, func.count(Progress.question_id))
            .join(Question, Question.topic_id == Topic.id)
            .join(Progress, Progress.question_id == Question.id)
            .where(Progress.status == ProgressStatus.MASTERED)
            .group_by(Topic.section_id)
        )).all()
    )
    section_stats = {
        s.id: {
            "topics":    topic_counts.get(s.id, 0),
            "questions": question_counts.get(s.id, 0),
            "mastered":  mastered_counts.get(s.id, 0),
        }
        for s in sections
    }

    return templates.TemplateResponse(
        "home.html",
        {"request": request, "sections": sections, "section_stats": section_stats},
    )


# ============================================================
# SECTION (topics list)
# ============================================================

@app.get("/section/{section_slug}", response_class=HTMLResponse)
async def section_page(
    request: Request, section_slug: str, session: AsyncSession = SessionDep
):
    section = await sections_repo.get_by_slug(session, section_slug)
    if section is None:
        raise HTTPException(404, "section not found")

    topics = sorted(section.topics, key=lambda t: (t.sort_order, t.name))
    topic_ids = [t.id for t in topics]

    totals_rows = (await session.execute(
        select(Question.topic_id, func.count(Question.id))
        .where(Question.topic_id.in_(topic_ids))
        .group_by(Question.topic_id)
    )).all() if topic_ids else []
    totals = {r[0]: r[1] for r in totals_rows}

    mastered_rows = (await session.execute(
        select(Question.topic_id, func.count(Progress.question_id))
        .join(Progress, Progress.question_id == Question.id)
        .where(
            Question.topic_id.in_(topic_ids),
            Progress.status == ProgressStatus.MASTERED,
        )
        .group_by(Question.topic_id)
    )).all() if topic_ids else []
    studying_rows = (await session.execute(
        select(Question.topic_id, func.count(Progress.question_id))
        .join(Progress, Progress.question_id == Question.id)
        .where(
            Question.topic_id.in_(topic_ids),
            Progress.status == ProgressStatus.STUDYING,
        )
        .group_by(Question.topic_id)
    )).all() if topic_ids else []
    mastered_map = {r[0]: r[1] for r in mastered_rows}
    studying_map = {r[0]: r[1] for r in studying_rows}

    topic_stats = {
        t.id: {
            "total":    totals.get(t.id, 0),
            "mastered": mastered_map.get(t.id, 0),
            "studying": studying_map.get(t.id, 0),
        }
        for t in topics
    }

    # Optional grouped layout for the software-engineer section.
    # Topics are bucketed by slug prefix (os-/dbms-/net-); other sections stay flat.
    topic_groups: dict[str, list] | None = None
    if section.slug == "software-engineer":
        groups: dict[str, list] = {
            "Operating Systems": [],
            "Databases": [],
            "Computer Networks": [],
            "Other": [],
        }
        for t in topics:
            if t.slug.startswith("os-"):
                groups["Operating Systems"].append(t)
            elif t.slug.startswith("dbms-"):
                groups["Databases"].append(t)
            elif t.slug.startswith("net-"):
                groups["Computer Networks"].append(t)
            else:
                groups["Other"].append(t)
        if not groups["Other"]:
            del groups["Other"]
        topic_groups = groups

    return templates.TemplateResponse(
        "section.html",
        {
            "request": request,
            "section": section,
            "topics": topics,
            "topic_stats": topic_stats,
            "topic_groups": topic_groups,
        },
    )


# ============================================================
# TOPIC (question list)
# ============================================================

@app.get("/section/{section_slug}/{topic_slug}", response_class=HTMLResponse)
async def topic_page(
    request: Request,
    section_slug: str,
    topic_slug: str,
    session: AsyncSession = SessionDep,
):
    section = await sections_repo.get_by_slug(session, section_slug)
    if section is None:
        raise HTTPException(404, "section not found")
    topic = await topics_repo.get_by_section_and_slug(session, section.id, topic_slug)
    if topic is None:
        raise HTTPException(404, "topic not found")

    stmt = (
        select(Question)
        .options(selectinload(Question.progress), selectinload(Question.bookmark))
        .where(Question.topic_id == topic.id)
        .order_by(Question.sort_order, Question.id)
    )
    questions = list((await session.execute(stmt)).scalars())

    return templates.TemplateResponse(
        "topic.html",
        {
            "request": request,
            "section": section,
            "topic": topic,
            "questions": questions,
        },
    )


# ============================================================
# QUESTION VIEWER
# ============================================================

@app.get("/section/{section_slug}/{topic_slug}/{question_slug}", response_class=HTMLResponse)
async def question_page(
    request: Request,
    section_slug: str,
    topic_slug: str,
    question_slug: str,
    session: AsyncSession = SessionDep,
):
    section = await sections_repo.get_by_slug(session, section_slug)
    if section is None:
        raise HTTPException(404, "section not found")
    topic = await topics_repo.get_by_section_and_slug(session, section.id, topic_slug)
    if topic is None:
        raise HTTPException(404, "topic not found")
    question_stub = await questions_repo.get_by_topic_and_slug(session, topic.id, question_slug)
    if question_stub is None:
        raise HTTPException(404, "question not found")
    question = await questions_repo.get_by_id(session, question_stub.id)

    prev_q = (await session.execute(
        select(Question)
        .where(
            Question.topic_id == topic.id,
            or_(
                Question.sort_order < question.sort_order,
                and_(
                    Question.sort_order == question.sort_order,
                    Question.id < question.id,
                ),
            ),
        )
        .order_by(Question.sort_order.desc(), Question.id.desc())
        .limit(1)
    )).scalar_one_or_none()
    next_q = (await session.execute(
        select(Question)
        .where(
            Question.topic_id == topic.id,
            or_(
                Question.sort_order > question.sort_order,
                and_(
                    Question.sort_order == question.sort_order,
                    Question.id > question.id,
                ),
            ),
        )
        .order_by(Question.sort_order, Question.id)
        .limit(1)
    )).scalar_one_or_none()

    related = await related_repo.fetch_related(session, question.id, limit=8)

    return templates.TemplateResponse(
        "question.html",
        {
            "request": request,
            "section": section,
            "topic": topic,
            "question": question,
            "answer": question.answer,
            "progress": question.progress,
            "note": question.note,
            "body_html": md_render(question.body),
            "prev_q": prev_q,
            "next_q": next_q,
            "related": related,
        },
    )


# ============================================================
# QUESTION ACTIONS (reveal / progress / bookmark / notes)
# ============================================================
# Implemented in app/api/routes/question_actions.py and mounted below.


# ============================================================
# SEARCH + BOOKMARKS PAGES
# ============================================================

@app.get("/search", response_class=HTMLResponse)
async def search_page(
    request: Request,
    q: str | None = None,
    difficulty: str | None = None,
    company: str | None = None,
    tag: str | None = None,
    session: AsyncSession = SessionDep,
):
    diff = None
    if difficulty:
        try:
            diff = Difficulty(difficulty)
        except ValueError:
            pass

    results: list = []
    if any([q, difficulty, company, tag]):
        results = await questions_repo.search(
            session, query=q, difficulty=diff, company=company, tag=tag, limit=200
        )
    return templates.TemplateResponse(
        "search.html",
        {
            "request": request,
            "q": q,
            "difficulty": difficulty,
            "company": company,
            "tag": tag,
            "results": results,
        },
    )


@app.get("/bookmarks", response_class=HTMLResponse)
async def bookmarks_page(request: Request, session: AsyncSession = SessionDep):
    results = await questions_repo.search(session, bookmarked_only=True, limit=500)
    return templates.TemplateResponse(
        "bookmarks.html", {"request": request, "results": results}
    )


# ============================================================
# MOCK INTERVIEW
# ============================================================

@app.get("/mock", response_class=HTMLResponse)
async def mock_start_page(request: Request, session: AsyncSession = SessionDep):
    sections = await sections_repo.list_all(session)
    recent = await mock_repo.list_recent_sessions(session, limit=10)
    return templates.TemplateResponse(
        "mock_start.html",
        {"request": request, "sections": sections, "recent": recent},
    )


@app.post("/mock/start")
async def mock_start(
    section_slug: str = Form(""),
    difficulty: str = Form(""),
    company: str = Form(""),
    target_count: int = Form(10),
    session: AsyncSession = SessionDep,
):
    diff = None
    if difficulty:
        try:
            diff = Difficulty(difficulty)
        except ValueError:
            pass

    # Pick the question pool now and record it in filters; we re-fetch by id
    # during the session so the order stays stable even if seeded data changes.
    questions = await mock_repo.pick_questions(
        session,
        section_slug=section_slug or None,
        difficulty=diff,
        company=company or None,
        target_count=max(1, min(50, int(target_count))),
    )
    if not questions:
        raise HTTPException(400, "No questions match those filters - try widening them.")

    # Decide mode label
    if company:
        mode = MockMode.COMPANY
    elif diff is not None:
        mode = MockMode.DIFFICULTY
    elif section_slug:
        mode = MockMode.CATEGORY
    else:
        mode = MockMode.RANDOM

    new_session = await mock_repo.create_session(
        session,
        mode=mode,
        filters={
            "section_slug": section_slug or None,
            "difficulty": difficulty or None,
            "company": company or None,
            "question_ids": [q.id for q in questions],
        },
        target_count=len(questions),
        duration_seconds=None,
    )
    return RedirectResponse(f"/mock/{new_session.id}/q/1", status_code=303)


@app.get("/mock/{session_id}/q/{position}", response_class=HTMLResponse)
async def mock_session_question(
    request: Request,
    session_id: int,
    position: int,
    session: AsyncSession = SessionDep,
):
    sess = await mock_repo.get_session(session, session_id)
    if sess is None:
        raise HTTPException(404, "mock session not found")
    ids = (sess.filters or {}).get("question_ids", [])
    if not (1 <= position <= len(ids)):
        return RedirectResponse(f"/mock/{session_id}/finish", status_code=303)

    qid = ids[position - 1]
    question = await questions_repo.get_by_id(session, qid)
    if question is None:
        raise HTTPException(404, "question gone")

    # Record presentation (deduplicate: only create attempt if this question
    # doesn't already have one in this session — rated or not)
    if not any(a.question_id == qid for a in sess.attempts):
        await mock_repo.add_attempt(session, session_id=session_id, question_id=qid)

    return templates.TemplateResponse(
        "mock_session.html",
        {
            "request": request,
            "session": sess,
            "position": position,
            "total": len(ids),
            "question": question,
            "answer": question.answer,
            "body_html": md_render(question.body),
        },
    )


@app.post("/mock/{session_id}/q/{position}/rate")
async def mock_rate(
    session_id: int,
    position: int,
    rating: str = Form(...),
    session: AsyncSession = SessionDep,
):
    sess = await mock_repo.get_session(session, session_id)
    if sess is None:
        raise HTTPException(404)
    ids = (sess.filters or {}).get("question_ids", [])
    if not (1 <= position <= len(ids)):
        return RedirectResponse(f"/mock/{session_id}/finish", status_code=303)
    qid = ids[position - 1]

    # Find the most recent unrated attempt for this question in this session
    attempt = next(
        (a for a in reversed(sess.attempts) if a.question_id == qid and a.self_rating is None),
        None,
    )
    if attempt is not None:
        try:
            r = AttemptRating(rating)
        except ValueError as e:
            raise HTTPException(400, f"invalid rating: {rating}") from e
        await mock_repo.rate_attempt(session, attempt_id=attempt.id, rating=r)

    if position >= len(ids):
        await mock_repo.finish_session(session, session_id)
        return RedirectResponse(f"/mock/{session_id}/finish", status_code=303)
    return RedirectResponse(f"/mock/{session_id}/q/{position + 1}", status_code=303)


@app.get("/mock/{session_id}/finish", response_class=HTMLResponse)
async def mock_finish(
    request: Request, session_id: int, session: AsyncSession = SessionDep
):
    sess = await mock_repo.get_session(session, session_id)
    if sess is None:
        raise HTTPException(404)
    if sess.finished_at is None:
        await mock_repo.finish_session(session, session_id)
        sess = await mock_repo.get_session(session, session_id)

    # Hydrate question + topic + section for each attempt
    from sqlalchemy.orm import selectinload as _sel

    from app.db.models import MockAttempt as _MA, Question as _Q, Topic as _T

    stmt = (
        select(_MA)
        .options(_sel(_MA.question).selectinload(_Q.topic).selectinload(_T.section))
        .where(_MA.session_id == session_id)
        .order_by(_MA.id)
    )
    attempts = list((await session.execute(stmt)).scalars())

    counts = {"correct": 0, "partial": 0, "wrong": 0, "skipped": 0}
    for a in attempts:
        if a.self_rating:
            counts[a.self_rating.value] = counts.get(a.self_rating.value, 0) + 1

    return templates.TemplateResponse(
        "mock_summary.html",
        {
            "request": request,
            "session": sess,
            "attempts": attempts,
            "counts": counts,
        },
    )


# ============================================================
# PROGRESS DASHBOARD
# ============================================================

@app.get("/progress", response_class=HTMLResponse)
async def progress_page(request: Request, session: AsyncSession = SessionDep):
    # Totals
    total_q = (await session.execute(select(func.count(Question.id)))).scalar() or 0
    status_counts = await progress_repo.counts_by_status(session)
    bookmark_count = (await session.execute(select(func.count(Bookmark.question_id)))).scalar() or 0

    totals = {
        "total": total_q,
        "studying": status_counts.get("studying", 0),
        "mastered": status_counts.get("mastered", 0),
        "bookmarks": bookmark_count,
    }

    # By section
    rows = (await session.execute(
        select(
            Section.slug.label("section_slug"),
            Section.name.label("section_name"),
            Section.sort_order,
            func.count(Question.id).label("total"),
        )
        .join(Topic, Topic.section_id == Section.id)
        .join(Question, Question.topic_id == Topic.id, isouter=True)
        .group_by(Section.id, Section.slug, Section.name, Section.sort_order)
        .order_by(Section.sort_order)
    )).all()
    # Pull mastered + studying per section separately to avoid the conditional-cast complication
    mastered_by_section = dict((await session.execute(
        select(Section.slug, func.count(Progress.question_id))
        .join(Topic, Topic.section_id == Section.id)
        .join(Question, Question.topic_id == Topic.id)
        .join(Progress, Progress.question_id == Question.id)
        .where(Progress.status == ProgressStatus.MASTERED)
        .group_by(Section.slug)
    )).all())
    studying_by_section = dict((await session.execute(
        select(Section.slug, func.count(Progress.question_id))
        .join(Topic, Topic.section_id == Section.id)
        .join(Question, Question.topic_id == Topic.id)
        .join(Progress, Progress.question_id == Question.id)
        .where(Progress.status == ProgressStatus.STUDYING)
        .group_by(Section.slug)
    )).all())

    by_section = [
        {
            "section_slug": r.section_slug,
            "section_name": r.section_name,
            "total": r.total or 0,
            "mastered": mastered_by_section.get(r.section_slug, 0),
            "studying": studying_by_section.get(r.section_slug, 0),
        }
        for r in rows
    ]

    weak = await progress_repo.weak_topics(session, limit=8)
    recent = await progress_repo.recent_reviews(session, limit=10)
    streak = await progress_repo.streak_days(session)

    return templates.TemplateResponse(
        "progress.html",
        {
            "request": request,
            "totals": totals,
            "by_section": by_section,
            "weak": weak,
            "recent": recent,
            "streak": streak,
        },
    )
