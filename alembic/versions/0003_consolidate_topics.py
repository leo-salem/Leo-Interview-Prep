"""Consolidate topic slugs after the §6 content reorganization.

Read-only renames - move every child row from an old topic to a new one,
then drop the orphan topic. Idempotent: if the new slug already exists
under the right section, merge into it; otherwise just rename.

Why this exists:
  - app/services/content_loader.py upserts on (section_id, topic.slug).
    Renaming a topic in YAML creates a NEW topic row; the old one
    becomes orphaned and keeps any progress/bookmark/note FK rows
    pointing at it. This migration moves those FKs.
  - Run AFTER all YAML files have been renamed (so the new topic rows
    already exist post-seed), then re-seed once more for safety.

Run:
    docker compose exec api alembic upgrade head
    docker compose exec api python -m scripts.seed_content

Revision ID: 0003
Revises: 0002
Create Date: 2026-05-18
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# (section_slug, old_topic_slug, new_topic_slug, new_topic_name)
# Only includes renames we ACTUALLY ship YAML for; safe no-op if
# the old slug doesn't exist in the DB.
RENAMES: list[tuple[str, str, str, str]] = [
    # ---- software-engineer / OS split ----
    ("software-engineer", "operating-systems", "os-primer", "Operating Systems - Primer"),
    ("software-engineer", "synchronization-deep", "os-synchronization", "OS - Synchronization, Deadlock, IPC"),
    # scheduling-and-memory-deep is intentionally LEFT in place;
    # the split into os-scheduling + os-memory-management happens
    # in a follow-up migration after both YAMLs are populated.
    # ---- backend-engineer ----
    ("backend-engineer", "authentication-jwt", "auth-jwt-oauth", "Auth - JWT, OAuth2, OIDC"),
    ("backend-engineer", "kafka-and-messaging-deep", "messaging-queues", "Messaging - Kafka, RabbitMQ, SQS"),
    # ---- java-developer ----
    ("java-developer", "spring-boot", "spring-core", "Spring - Core (IoC, AOP, Beans)"),
    ("java-developer", "spring-deep", "spring-web-security", "Spring - Web, Security, Filters"),
    ("java-developer", "concurrency-deep", "concurrency-primitives", "Java Concurrency - Primitives"),
    # ---- system-design ----
    ("system-design", "fundamentals", "sd-fundamentals", "System Design - Fundamentals (Primer)"),
]


def _exec(stmt: str, **params) -> sa.engine.CursorResult:
    return op.get_bind().execute(sa.text(stmt), params)


def upgrade() -> None:
    for section_slug, old_slug, new_slug, new_name in RENAMES:
        # Resolve section id
        section_id = _exec(
            "SELECT id FROM sections WHERE slug = :slug",
            slug=section_slug,
        ).scalar()
        if section_id is None:
            continue  # section missing - nothing to do

        # Locate old + new topic rows
        old_id = _exec(
            "SELECT id FROM topics WHERE section_id = :sid AND slug = :slug",
            sid=section_id, slug=old_slug,
        ).scalar()
        new_id = _exec(
            "SELECT id FROM topics WHERE section_id = :sid AND slug = :slug",
            sid=section_id, slug=new_slug,
        ).scalar()

        if old_id is None:
            # nothing to rename; new might already be in place
            continue

        if new_id is None:
            # Pure rename: just update slug + name on the existing row.
            _exec(
                "UPDATE topics SET slug = :new_slug, name = :new_name "
                "WHERE id = :old_id",
                new_slug=new_slug, new_name=new_name, old_id=old_id,
            )
            continue

        # Both exist - merge. Move FK-pointing rows from old -> new.
        # Tables that reference topic_id:
        #   questions.topic_id, resource_refs.topic_id
        # (progress / bookmark / note reference question_id, which we
        #  don't need to touch as long as the question moves cleanly.)
        _exec(
            "UPDATE questions SET topic_id = :new_id WHERE topic_id = :old_id",
            new_id=new_id, old_id=old_id,
        )
        _exec(
            "UPDATE resource_refs SET topic_id = :new_id WHERE topic_id = :old_id",
            new_id=new_id, old_id=old_id,
        )
        # Delete orphan
        _exec("DELETE FROM topics WHERE id = :old_id", old_id=old_id)


def downgrade() -> None:
    # Downgrade is a no-op by design - we don't track "which topic owned
    # this question originally", so a faithful reverse isn't possible.
    # Restore from a YAML reseed if needed.
    pass
