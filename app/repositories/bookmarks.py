from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Bookmark


async def toggle(session: AsyncSession, question_id: int) -> bool:
    """Returns the new bookmarked state."""
    existing = await session.get(Bookmark, question_id)
    if existing:
        await session.delete(existing)
        return False
    session.add(Bookmark(question_id=question_id))
    return True
