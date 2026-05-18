"""Deterministic duplicate detection for questions.

Two layers:

1. **Normalized exact-match** via SHA-256 of a normalized representation.
   Catches re-wordings that differ only in punctuation / stopwords / case.

2. **Fuzzy match** via trigram similarity (Postgres pg_trgm). Returns
   questions whose normalized title is "close enough" to a candidate's.

This is NOT semantic — two questions about the same concept written with
fully different vocabulary will slip through. That's the deterministic
trade-off for staying local-only + AI-free.
"""
from __future__ import annotations

import hashlib
import re

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Question


# Compact English stopword list — enough to collapse common rewordings
# without changing technical meaning.
_STOPWORDS = {
    "a", "an", "the", "of", "to", "in", "on", "for", "with", "and", "or",
    "but", "is", "are", "was", "were", "be", "being", "been",
    "what", "whats", "which", "when", "where", "why", "how", "who",
    "does", "do", "did", "can", "could", "would", "should", "will",
    "i", "you", "we", "they", "it", "this", "that", "these", "those",
    "explain", "describe", "tell", "me", "about", "us", "your",
    "difference", "differences", "between", "vs",
    "give", "provide", "show", "list",
    "internal", "internally", "internals",
    "work", "works", "working",
}


_TOKEN_RE = re.compile(r"[a-z0-9]+")


def normalize_title(title: str) -> str:
    """Lowercase, strip punctuation, drop stopwords, sort tokens.

    Examples:
      "How does HashMap work internally?"        -> "hashmap"
      "Explain internal working of HashMap"      -> "hashmap"
      "ArrayList vs LinkedList - when to use?"   -> "arraylist linkedlist use when"
    """
    if not title:
        return ""
    tokens = _TOKEN_RE.findall(title.lower())
    keep = [t for t in tokens if t not in _STOPWORDS]
    keep.sort()
    return " ".join(keep)


def title_hash(title: str) -> str:
    """SHA-256 of the normalized title. Stable, comparable across runs."""
    return hashlib.sha256(normalize_title(title).encode("utf-8")).hexdigest()


async def find_normalized_match(
    session: AsyncSession, *, title: str, exclude_id: int | None = None
) -> Question | None:
    """Returns the existing question with an identical normalized title, if any."""
    h = title_hash(title)
    stmt = select(Question).where(Question.title_hash == h)
    if exclude_id is not None:
        stmt = stmt.where(Question.id != exclude_id)
    return (await session.execute(stmt)).scalars().first()


async def find_fuzzy_matches(
    session: AsyncSession,
    *,
    title: str,
    threshold: float = 0.55,
    limit: int = 5,
    exclude_id: int | None = None,
) -> list[tuple[Question, float]]:
    """Trigram similarity against `title_normalized`. Returns matches sorted
    by similarity desc. Requires pg_trgm extension (created by migration 0002).
    """
    needle = normalize_title(title)
    if not needle:
        return []

    sim = func.similarity(Question.title_normalized, needle)
    stmt = (
        select(Question, sim.label("sim"))
        .where(sim >= threshold)
        .order_by(sim.desc())
        .limit(limit)
    )
    if exclude_id is not None:
        stmt = stmt.where(Question.id != exclude_id)
    rows = (await session.execute(stmt)).all()
    return [(r[0], float(r[1])) for r in rows]
