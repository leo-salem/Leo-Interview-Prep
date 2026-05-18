from __future__ import annotations

import html as _html

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pathlib import Path
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import SessionDep
from app.db.models import ProgressStatus
from app.repositories import answers as answers_repo
from app.repositories import bookmarks as bookmarks_repo
from app.repositories import notes as notes_repo
from app.repositories import progress as progress_repo
from app.repositories import questions as questions_repo
from app.utils.markdown import render as md_render

router = APIRouter()

TEMPLATES_DIR = Path(__file__).resolve().parents[2] / "dashboard" / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


# ============================================================
# REVEAL ENDPOINTS (HTMX fragments)
# ============================================================

# Maps {section} slug -> (heading text, Answer attribute name)
_REVEAL_SECTIONS: dict[str, tuple[str, str]] = {
    "hint": ("Hint", "hint"),
    "answer": ("Answer", "brief"),
    "deep": ("Deep explanation", "deep"),
    "mistakes": ("Common mistakes / interview traps", "common_mistakes"),
    "realworld": ("Real-world examples", "real_world_examples"),
    "tradeoffs": ("Tradeoffs / performance notes", "tradeoffs"),
}

# Fallback text shown when the requested section has no content.
_REVEAL_EMPTY: dict[str, str] = {
    "hint": "<em>No hint available.</em>",
    "answer": "<em>No answer recorded.</em>",
    "deep": "<em>No deep explanation recorded.</em>",
    "mistakes": "<em>No common-mistakes section recorded.</em>",
    "realworld": "<em>No real-world examples recorded.</em>",
    "tradeoffs": "<em>No tradeoffs section recorded.</em>",
}


@router.post("/q/{question_id}/reveal/{section}", response_class=HTMLResponse)
async def reveal_section(
    question_id: int, section: str, session: AsyncSession = SessionDep
):
    if section not in _REVEAL_SECTIONS:
        raise HTTPException(404, f"unknown reveal section: {section}")

    heading, attr = _REVEAL_SECTIONS[section]
    answer = await answers_repo.get_for_question(session, question_id)

    if section == "answer":
        if answer is None:
            return HTMLResponse(_REVEAL_EMPTY[section])
        await progress_repo.mark_revealed(session, question_id)

        snippets_html = ""
        for snip in (answer.code_snippets or []):
            lang = snip.get("language", "")
            caption = snip.get("caption", "")
            code = snip.get("code", "")
            cap_html = (
                f'<div class="snippet-caption">{_html.escape(caption)}</div>'
                if caption
                else ""
            )
            code_html = _html.escape(code)
            snippets_html += (
                f'<div class="snippet">{cap_html}'
                f'<pre><code class="language-{_html.escape(lang)}">{code_html}</code></pre></div>'
            )

        diagram_html = ""
        if answer.diagram:
            diagram_html = (
                '<div class="snippet"><div class="snippet-caption">Diagram</div>'
                f'<pre>{_html.escape(answer.diagram)}</pre></div>'
            )

        return HTMLResponse(
            f'<div class="answer-card"><h4>{heading}</h4>{md_render(answer.brief)}'
            f"{snippets_html}{diagram_html}</div>"
        )

    value = getattr(answer, attr, None) if answer is not None else None
    if answer is None or not value:
        return HTMLResponse(_REVEAL_EMPTY[section])
    return HTMLResponse(
        f'<div class="answer-card"><h4>{heading}</h4>{md_render(value)}</div>'
    )


# ============================================================
# PROGRESS PANEL ACTIONS
# ============================================================

async def _render_progress_panel(
    request: Request, question_id: int, session: AsyncSession
) -> HTMLResponse:
    question = await questions_repo.get_by_id(session, question_id)
    if question is None:
        raise HTTPException(404)
    return templates.TemplateResponse(
        "partials/progress_panel.html",
        {"request": request, "question": question, "progress": question.progress},
    )


@router.post("/q/{question_id}/status/{status}", response_class=HTMLResponse)
async def set_status(
    request: Request, question_id: int, status: str, session: AsyncSession = SessionDep
):
    try:
        st = ProgressStatus(status)
    except ValueError as e:
        raise HTTPException(400, f"invalid status: {status}") from e
    await progress_repo.set_status(session, question_id, st)
    return await _render_progress_panel(request, question_id, session)


@router.post("/q/{question_id}/confidence/{level}", response_class=HTMLResponse)
async def set_confidence(
    request: Request, question_id: int, level: int, session: AsyncSession = SessionDep
):
    await progress_repo.set_confidence(session, question_id, int(level))
    return await _render_progress_panel(request, question_id, session)


# ============================================================
# BOOKMARK + NOTES
# ============================================================

@router.post("/q/{question_id}/bookmark", response_class=HTMLResponse)
async def toggle_bookmark(question_id: int, session: AsyncSession = SessionDep):
    is_bookmarked = await bookmarks_repo.toggle(session, question_id)
    label = "* Bookmarked" if is_bookmarked else "+ Bookmark"
    return HTMLResponse(
        f'<button class="btn btn-ghost" '
        f'hx-post="/q/{question_id}/bookmark" '
        f'hx-target="#bookmark-btn" hx-swap="outerHTML" '
        f'id="bookmark-btn">{label}</button>'
    )


@router.post("/q/{question_id}/notes", response_class=HTMLResponse)
async def save_notes(
    question_id: int, content: str = Form(""), session: AsyncSession = SessionDep
):
    await notes_repo.save(session, question_id, content)
    return HTMLResponse(
        '<span id="notes-saved" class="notes-saved" style="display:inline;">saved</span>'
    )
