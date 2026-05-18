from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Note


async def get(session: AsyncSession, question_id: int) -> Note | None:
    return await session.get(Note, question_id)


async def save(session: AsyncSession, question_id: int, content: str) -> Note:
    n = await get(session, question_id)
    if n is None:
        n = Note(question_id=question_id, content=content)
        session.add(n)
    else:
        n.content = content
    return n
