"""expand question schema: hint+short+deep+mistakes+tradeoffs+real-world+
   related-concepts+frequency+quality, related_questions linking table,
   spaced_repetition table, pg_trgm extension + fuzzy search index.

Revision ID: 0002
Revises: 0001
Create Date: 2026-05-17
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ---- extensions ----
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    # ---- expand answers with the richer reveal layers ----
    op.add_column("answers", sa.Column("common_mistakes",    sa.Text()))
    op.add_column("answers", sa.Column("real_world_examples", sa.Text()))
    op.add_column("answers", sa.Column("tradeoffs",           sa.Text()))
    op.add_column("answers", sa.Column("related_concepts",
                                       sa.JSON(), nullable=False,
                                       server_default=sa.text("'[]'::json")))

    # ---- expand questions with quality + frequency + dedup signals ----
    op.add_column("questions", sa.Column("frequency",        sa.String(20),
                                          nullable=False, server_default="medium"))
    op.add_column("questions", sa.Column("quality_score",    sa.Float(),
                                          nullable=False, server_default="50"))
    op.add_column("questions", sa.Column("clarity_score",    sa.Float(),
                                          nullable=False, server_default="50"))
    op.add_column("questions", sa.Column("interview_relevance", sa.Float(),
                                          nullable=False, server_default="50"))
    # Title hash for fast exact-after-normalisation dedup checks
    op.add_column("questions", sa.Column("title_hash",       sa.String(64)))
    # Normalised title (stopword-stripped, sorted tokens) for fuzzy compare
    op.add_column("questions", sa.Column("title_normalized", sa.String(500)))

    op.create_index("ix_questions_title_hash", "questions", ["title_hash"])
    op.create_index("ix_questions_frequency",  "questions", ["frequency"])

    # ---- trigram index on title + normalized title for fuzzy search ----
    op.execute(
        "CREATE INDEX ix_questions_title_trgm "
        "ON questions USING gin (title gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX ix_questions_titlenorm_trgm "
        "ON questions USING gin (title_normalized gin_trgm_ops)"
    )

    # ---- related questions (knowledge graph) ----
    op.create_table(
        "related_questions",
        sa.Column("question_id_a", sa.Integer(),
                  sa.ForeignKey("questions.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("question_id_b", sa.Integer(),
                  sa.ForeignKey("questions.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("relation",  sa.String(40), nullable=False,
                  server_default="related"),   # prerequisite | related | followup | duplicate
        sa.Column("weight",    sa.Float(),     nullable=False, server_default="1.0"),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_related_q_a", "related_questions", ["question_id_a"])
    op.create_index("ix_related_q_b", "related_questions", ["question_id_b"])

    # ---- spaced repetition (SM-2 hook on top of existing Progress) ----
    op.create_table(
        "spaced_repetition",
        sa.Column("question_id", sa.Integer(),
                  sa.ForeignKey("questions.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("ease_factor",      sa.Float(),   nullable=False, server_default="2.5"),
        sa.Column("interval_days",    sa.Integer(), nullable=False, server_default="0"),
        sa.Column("repetition_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_grade",       sa.Integer()),   # 0-5 SM-2 grade
        sa.Column("next_review_at",   sa.DateTime(timezone=True)),
        sa.Column("last_reviewed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_sr_next_review", "spaced_repetition", ["next_review_at"])


def downgrade() -> None:
    op.drop_index("ix_sr_next_review", table_name="spaced_repetition")
    op.drop_table("spaced_repetition")

    op.drop_index("ix_related_q_b", table_name="related_questions")
    op.drop_index("ix_related_q_a", table_name="related_questions")
    op.drop_table("related_questions")

    op.execute("DROP INDEX IF EXISTS ix_questions_titlenorm_trgm")
    op.execute("DROP INDEX IF EXISTS ix_questions_title_trgm")
    op.drop_index("ix_questions_frequency", table_name="questions")
    op.drop_index("ix_questions_title_hash", table_name="questions")

    op.drop_column("questions", "title_normalized")
    op.drop_column("questions", "title_hash")
    op.drop_column("questions", "interview_relevance")
    op.drop_column("questions", "clarity_score")
    op.drop_column("questions", "quality_score")
    op.drop_column("questions", "frequency")

    op.drop_column("answers", "related_concepts")
    op.drop_column("answers", "tradeoffs")
    op.drop_column("answers", "real_world_examples")
    op.drop_column("answers", "common_mistakes")
