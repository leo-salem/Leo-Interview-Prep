"""Drop legacy software-engineer monolith topics after the §6 split.

Three legacy YAML files were retired in favor of focused split topics:
    dbms                        -> dbms-fundamentals
                                 + dbms-transactions-acid
                                 + dbms-indexing-query-perf
    networks                    -> net-osi-tcp-udp
                                 + net-http-tls
                                 + net-routing-congestion
    scheduling-and-memory-deep  -> os-scheduling
                                 + os-memory-management
                                 (some material also lives in os-system-calls-ipc)

Because the content_loader keys topics on (section_id, slug), removing the
YAMLs leaves the old topic rows (and their questions + user-state) orphaned
in the DB. This migration deletes those orphan rows in dependency order.

Idempotent: if a legacy topic is already gone, that slug is skipped.
Downgrade: no-op - we do not preserve dropped data; restore via YAML reseed.

Revision ID: 0004
Revises: 0003
Create Date: 2026-05-18
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


SECTION_SLUG = "software-engineer"

# Legacy monolith topic slugs that have been split apart and are no longer
# shipped as YAML files.
LEGACY_SLUGS: list[str] = [
    "dbms",
    "networks",
    "scheduling-and-memory-deep",
]


def _exec(stmt: str, **params) -> sa.engine.CursorResult:
    return op.get_bind().execute(sa.text(stmt), params)


def upgrade() -> None:
    bind = op.get_bind()

    # Resolve section once. If the SE section is missing entirely, nothing
    # to do - bail cleanly.
    section_id = _exec(
        "SELECT id FROM sections WHERE slug = :slug",
        slug=SECTION_SLUG,
    ).scalar()
    if section_id is None:
        return

    # Single transaction: alembic already runs inside one, but we guard
    # against partial cleanups by handling each slug atomically inside it.
    for slug in LEGACY_SLUGS:
        topic_id = _exec(
            "SELECT id FROM topics WHERE section_id = :sid AND slug = :slug",
            sid=section_id, slug=slug,
        ).scalar()

        if topic_id is None:
            # Already removed in a previous run / never existed - skip.
            continue

        # Collect question ids for this topic so we can clean child rows
        # in tables that don't have ON DELETE CASCADE wired through.
        question_ids = [
            row[0] for row in _exec(
                "SELECT id FROM questions WHERE topic_id = :tid",
                tid=topic_id,
            ).fetchall()
        ]

        if question_ids:
            # Use a parameterized IN clause via expanding bindparam.
            del_params = {"qids": tuple(question_ids)}
            in_clause = "question_id IN :qids"

            # Order matters only insofar as we want to drop the smallest
            # leaf tables first; everything FKs back to questions(id), so
            # answers/mock_attempts will cascade on the final question
            # DELETE, but progress/bookmarks/notes/spaced_repetition use
            # CASCADE too. Still, deleting them explicitly first keeps
            # this migration robust against any FK that might lack
            # ondelete=CASCADE in a future schema tweak.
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
    # the legacy topics need to come back.
    pass
