from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import Section


async def list_all(session: AsyncSession) -> list[Section]:
    stmt = select(Section).options(selectinload(Section.topics)).order_by(Section.sort_order, Section.name)
    return list((await session.execute(stmt)).scalars())


async def get_by_slug(session: AsyncSession, slug: str) -> Section | None:
    stmt = (
        select(Section)
        .options(selectinload(Section.topics), selectinload(Section.resources))
        .where(Section.slug == slug)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def upsert(
    session: AsyncSession,
    *,
    slug: str,
    name: str,
    description: str | None = None,
    icon: str | None = None,
    sort_order: int = 100,
) -> Section:
    existing = await get_by_slug(session, slug)
    if existing:
        existing.name = name
        existing.description = description
        existing.icon = icon
        existing.sort_order = sort_order
        return existing
    obj = Section(slug=slug, name=name, description=description, icon=icon, sort_order=sort_order)
    session.add(obj)
    await session.flush()
    return obj
