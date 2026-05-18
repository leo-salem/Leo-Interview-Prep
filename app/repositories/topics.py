from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import Topic


async def get_by_section_and_slug(
    session: AsyncSession, section_id: int, slug: str
) -> Topic | None:
    stmt = (
        select(Topic)
        .options(selectinload(Topic.questions), selectinload(Topic.resources))
        .where(Topic.section_id == section_id, Topic.slug == slug)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_for_section(session: AsyncSession, section_id: int) -> list[Topic]:
    stmt = (
        select(Topic)
        .where(Topic.section_id == section_id)
        .order_by(Topic.sort_order, Topic.name)
    )
    return list((await session.execute(stmt)).scalars())


async def upsert(
    session: AsyncSession,
    *,
    section_id: int,
    slug: str,
    name: str,
    description: str | None = None,
    sort_order: int = 100,
) -> Topic:
    existing = await get_by_section_and_slug(session, section_id, slug)
    if existing:
        existing.name = name
        existing.description = description
        existing.sort_order = sort_order
        return existing
    obj = Topic(
        section_id=section_id,
        slug=slug,
        name=name,
        description=description,
        sort_order=sort_order,
    )
    session.add(obj)
    await session.flush()
    return obj
