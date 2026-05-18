"""Rename behavioral + company topic slugs after YAML reorganization.

The YAML files for the behavioral and company sections were renamed to
adopt a consistent prefix convention (``behavioral-*`` / ``company*``).
Because the content_loader keys topics on (section_id, slug), renaming
a YAML creates a NEW topic row on the next seed; the old row hangs
around with any FK-pointing children (questions, resource_refs, plus
user-state rows reachable via questions).

This migration consolidates each rename by either:
  * pure UPDATE - if only the old row exists, just rewrite slug+name; or
  * MERGE       - if both rows exist (seed already created the new one),
                  move FK children from old -> new and drop the old row.

Renames:
    behavioral / star-prompts              -> behavioral-primer
    behavioral / conflict-and-disagreement -> behavioral-conflict
    behavioral / ownership-and-incidents   -> behavioral-ownership
    company    / big-tech-overview         -> companies-overview
    company    / amazon-loop               -> company-amazon

Idempotent: missing old slug is skipped. Downgrade is a no-op.

Revision ID: 0006
Revises: 0005
Create Date: 2026-05-18
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0006"
down_revision: Union[str, None] = "0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# (section_slug, old_topic_slug, new_topic_slug, new_topic_name)
RENAMES: list[tuple[str, str, str, str]] = [
    # ---- behavioral ----
    (
        "behavioral",
        "star-prompts",
        "behavioral-primer",
        "Behavioral - STAR Format + Common Prompts (Primer)",
    ),
    (
        "behavioral",
        "conflict-and-disagreement",
        "behavioral-conflict",
        "Behavioral - Conflict & Disagreement",
    ),
    (
        "behavioral",
        "ownership-and-incidents",
        "behavioral-ownership",
        "Behavioral - Ownership & Initiative",
    ),
    # ---- company ----
    (
        "company",
        "big-tech-overview",
        "companies-overview",
        "Big-Tech Quick Overview (Primer)",
    ),
    (
        "company",
        "amazon-loop",
        "company-amazon",
        "Amazon - Loop, LPs, Bar Raiser",
    ),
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
