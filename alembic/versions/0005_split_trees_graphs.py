"""Drop legacy dsa/trees-and-graphs topic after the split.

The monolith YAML ``content/dsa/trees-and-graphs.yaml`` has been split into
two focused topics:
    trees-and-graphs -> trees-patterns
                      + graphs-patterns

There is no clean 1:1 rename (questions go to one of two new topics), so
this migration simply drops the legacy topic row and any user-state rows
that reference its questions. The new topic rows + their questions are
created on the next ``scripts.seed_content`` run.

Idempotent: if the legacy topic is already gone, the migration is a no-op.
Downgrade: no-op - we do not preserve dropped data; restore via YAML reseed.

Revision ID: 0005
Revises: 0004
Create Date: 2026-05-18
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0005"
down_revision: Union[str, None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


SECTION_SLUG = "dsa"
LEGACY_SLUG = "trees-and-graphs"


def _exec(stmt: str, **params) -> sa.engine.CursorResult:
    return op.get_bind().execute(sa.text(stmt), params)


def upgrade() -> None:
    bind = op.get_bind()

    section_id = _exec(
        "SELECT id FROM sections WHERE slug = :slug",
        slug=SECTION_SLUG,
    ).scalar()
    if section_id is None:
        return

    topic_id = _exec(
        "SELECT id FROM topics WHERE section_id = :sid AND slug = :slug",
        sid=section_id, slug=LEGACY_SLUG,
    ).scalar()
    if topic_id is None:
        # Already removed in a previous run / never existed - skip.
        return

    # Collect question ids for this topic so we can clean child rows
    # in tables that don't have ON DELETE CASCADE wired through.
    question_ids = [
        row[0] for row in _exec(
            "SELECT id FROM questions WHERE topic_id = :tid",
            tid=topic_id,
        ).fetchall()
    ]

    if question_ids:
        del_params = {"qids": tuple(question_ids)}
        in_clause = "question_id IN :qids"

        # Drop user-state rows first. Same robustness rationale as 0004:
        # most of these have ON DELETE CASCADE today, but explicit deletes
        # keep this migration safe against future schema tweaks.
        for tbl in ("progress", "bookmarks", "notes", "spaced_repetition"):
            bind.execute(
                sa.text(f"DELETE FROM {tbl} WHERE {in_clause}").bindparams(
                    sa.bindparam("qids", expanding=True)
                ),
                del_params,
            )

        # related_questions has two FKs into questions - clean both sides.
        bind.execute(
            sa.text(
                "DELETE FROM related_questions "
                "WHERE question_id_a IN :qids OR question_id_b IN :qids"
            ).bindparams(sa.bindparam("qids", expanding=True)),
            del_params,
        )

        # Finally drop the questions themselves (answers cascade).
        bind.execute(
            sa.text("DELETE FROM questions WHERE id IN :qids").bindparams(
                sa.bindparam("qids", expanding=True)
            ),
            del_params,
        )

    # External resources hanging off the topic.
    _exec(
        "DELETE FROM resource_refs WHERE topic_id = :tid",
        tid=topic_id,
    )

    # And finally the topic row itself.
    _exec(
        "DELETE FROM topics WHERE id = :tid",
        tid=topic_id,
    )


def downgrade() -> None:
    # No-op: we don't preserve dropped data. Restore from YAML reseed if
    # the legacy topic needs to come back.
    pass
