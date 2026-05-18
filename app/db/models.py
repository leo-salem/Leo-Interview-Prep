from __future__ import annotations

import enum
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    JSON,
    DateTime,
    Enum as SAEnum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


# ===== Enums =====

class Difficulty(str, enum.Enum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


class ProgressStatus(str, enum.Enum):
    NEW = "new"             # never opened
    STUDYING = "studying"   # in progress, not confident
    MASTERED = "mastered"   # confident, won't show in default review


class MockMode(str, enum.Enum):
    RANDOM = "random"
    TIMED = "timed"
    CATEGORY = "category"
    COMPANY = "company"
    DIFFICULTY = "difficulty"


class AttemptRating(str, enum.Enum):
    CORRECT = "correct"
    PARTIAL = "partial"
    WRONG = "wrong"
    SKIPPED = "skipped"


class Frequency(str, enum.Enum):
    """How often this question shows up in real interviews."""
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class RelationKind(str, enum.Enum):
    PREREQUISITE = "prerequisite"
    RELATED = "related"
    FOLLOWUP = "followup"
    DUPLICATE = "duplicate"


# ===== Hierarchy: Section -> Topic -> Question -> Answer =====

class Section(Base):
    __tablename__ = "sections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    icon: Mapped[Optional[str]] = mapped_column(String(40))   # emoji or short tag for the card
    sort_order: Mapped[int] = mapped_column(Integer, default=100)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    topics: Mapped[list["Topic"]] = relationship(back_populates="section", order_by="Topic.sort_order")
    resources: Mapped[list["ResourceRef"]] = relationship(
        back_populates="section",
        primaryjoin="Section.id==ResourceRef.section_id",
    )


class Topic(Base):
    __tablename__ = "topics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    section_id: Mapped[int] = mapped_column(ForeignKey("sections.id", ondelete="CASCADE"), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, default=100)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    section: Mapped[Section] = relationship(back_populates="topics")
    questions: Mapped[list["Question"]] = relationship(
        back_populates="topic", order_by="Question.sort_order"
    )
    resources: Mapped[list["ResourceRef"]] = relationship(
        back_populates="topic",
        primaryjoin="Topic.id==ResourceRef.topic_id",
    )

    __table_args__ = (
        UniqueConstraint("section_id", "slug", name="uq_topics_section_slug"),
    )


class Question(Base):
    __tablename__ = "questions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("topics.id", ondelete="CASCADE"), nullable=False)
    slug: Mapped[str] = mapped_column(String(160), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    body: Mapped[Optional[str]] = mapped_column(Text)     # the question text / scenario (markdown)
    difficulty: Mapped[Difficulty] = mapped_column(
        SAEnum(Difficulty, native_enum=False),
        default=Difficulty.MEDIUM,
        nullable=False,
    )
    tags: Mapped[list] = mapped_column(JSON, default=list)
    follow_ups: Mapped[list] = mapped_column(JSON, default=list)
    companies: Mapped[list] = mapped_column(JSON, default=list)   # ["amazon", "google", ...]

    # ---- Quality + frequency + interview signals (Turn 5) ----
    # values_callable so the column persists "low"/"medium"/"high" (enum values)
    # rather than "LOW"/"MEDIUM"/"HIGH" (enum names) — matches the migration's
    # server_default and existing rows.
    frequency: Mapped[Frequency] = mapped_column(
        SAEnum(Frequency, native_enum=False,
               values_callable=lambda x: [e.value for e in x]),
        default=Frequency.MEDIUM,
        nullable=False,
    )
    quality_score:        Mapped[float] = mapped_column(Float, default=50.0, nullable=False)
    clarity_score:        Mapped[float] = mapped_column(Float, default=50.0, nullable=False)
    interview_relevance:  Mapped[float] = mapped_column(Float, default=50.0, nullable=False)

    # ---- Dedup signals (Turn 5) ----
    title_hash:       Mapped[Optional[str]] = mapped_column(String(64))   # sha256 of normalized
    title_normalized: Mapped[Optional[str]] = mapped_column(String(500))  # stopword-stripped, sorted tokens

    # Source provenance
    source_repo: Mapped[Optional[str]] = mapped_column(String(120))    # e.g. "in28minutes/spring-interview-guide"
    source_url: Mapped[Optional[str]] = mapped_column(String(800))
    source_section: Mapped[Optional[str]] = mapped_column(String(200))  # heading from source markdown

    sort_order: Mapped[int] = mapped_column(Integer, default=100)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    topic: Mapped[Topic] = relationship(back_populates="questions")
    answer: Mapped[Optional["Answer"]] = relationship(
        back_populates="question", uselist=False, cascade="all, delete-orphan"
    )
    progress: Mapped[Optional["Progress"]] = relationship(
        back_populates="question", uselist=False, cascade="all, delete-orphan"
    )
    bookmark: Mapped[Optional["Bookmark"]] = relationship(
        back_populates="question", uselist=False, cascade="all, delete-orphan"
    )
    note: Mapped[Optional["Note"]] = relationship(
        back_populates="question", uselist=False, cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("topic_id", "slug", name="uq_questions_topic_slug"),
        Index("ix_questions_difficulty", "difficulty"),
    )


class Answer(Base):
    """One-to-one with Question. Splits the answer into reveal layers."""

    __tablename__ = "answers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    question_id: Mapped[int] = mapped_column(
        ForeignKey("questions.id", ondelete="CASCADE"), unique=True, nullable=False
    )

    hint: Mapped[Optional[str]] = mapped_column(Text)              # 1-2 line nudge
    brief: Mapped[str] = mapped_column(Text, nullable=False)        # the standard answer
    deep: Mapped[Optional[str]] = mapped_column(Text)               # deep-dive explanation

    # ---- Richer reveal layers (Turn 5) ----
    common_mistakes:     Mapped[Optional[str]] = mapped_column(Text)
    real_world_examples: Mapped[Optional[str]] = mapped_column(Text)
    tradeoffs:           Mapped[Optional[str]] = mapped_column(Text)
    related_concepts:    Mapped[list]          = mapped_column(JSON, default=list)

    # Optional code samples; each item: {"language": "java", "caption": "...", "code": "..."}
    code_snippets: Mapped[list] = mapped_column(JSON, default=list)

    # Optional ASCII or mermaid diagram block (rendered as <pre>)
    diagram: Mapped[Optional[str]] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    question: Mapped[Question] = relationship(back_populates="answer")


# ===== External resources ("awesome-*" link cards) =====

class ResourceRef(Base):
    """External links from awesome-* repos. Attached to a topic OR a section."""

    __tablename__ = "resource_refs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    section_id: Mapped[Optional[int]] = mapped_column(ForeignKey("sections.id", ondelete="CASCADE"))
    topic_id: Mapped[Optional[int]] = mapped_column(ForeignKey("topics.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    url: Mapped[str] = mapped_column(String(1000), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    source_repo: Mapped[Optional[str]] = mapped_column(String(120))
    sort_order: Mapped[int] = mapped_column(Integer, default=100)

    section: Mapped[Optional[Section]] = relationship(
        back_populates="resources",
        primaryjoin="Section.id==ResourceRef.section_id",
        foreign_keys=[section_id],
    )
    topic: Mapped[Optional[Topic]] = relationship(
        back_populates="resources",
        primaryjoin="Topic.id==ResourceRef.topic_id",
        foreign_keys=[topic_id],
    )


# ===== Single-user state: Progress / Bookmark / Note =====

class Progress(Base):
    __tablename__ = "progress"

    question_id: Mapped[int] = mapped_column(
        ForeignKey("questions.id", ondelete="CASCADE"), primary_key=True
    )
    status: Mapped[ProgressStatus] = mapped_column(
        SAEnum(ProgressStatus, native_enum=False),
        default=ProgressStatus.NEW,
        nullable=False,
    )
    confidence: Mapped[int] = mapped_column(Integer, default=0)  # 0 unset, 1-5 user rating
    review_count: Mapped[int] = mapped_column(Integer, default=0)
    last_reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    first_revealed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    question: Mapped[Question] = relationship(back_populates="progress")


class Bookmark(Base):
    __tablename__ = "bookmarks"

    question_id: Mapped[int] = mapped_column(
        ForeignKey("questions.id", ondelete="CASCADE"), primary_key=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    question: Mapped[Question] = relationship(back_populates="bookmark")


class Note(Base):
    __tablename__ = "notes"

    question_id: Mapped[int] = mapped_column(
        ForeignKey("questions.id", ondelete="CASCADE"), primary_key=True
    )
    content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    question: Mapped[Question] = relationship(back_populates="note")


# ===== Mock interview sessions =====

class MockSession(Base):
    __tablename__ = "mock_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    mode: Mapped[MockMode] = mapped_column(SAEnum(MockMode, native_enum=False), nullable=False)
    filters: Mapped[dict] = mapped_column(JSON, default=dict)
    duration_seconds: Mapped[Optional[int]] = mapped_column(Integer)
    target_count: Mapped[int] = mapped_column(Integer, default=10)

    attempts: Mapped[list["MockAttempt"]] = relationship(
        back_populates="session", cascade="all, delete-orphan", order_by="MockAttempt.id"
    )


class MockAttempt(Base):
    __tablename__ = "mock_attempts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = mapped_column(
        ForeignKey("mock_sessions.id", ondelete="CASCADE"), nullable=False
    )
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), nullable=False)
    presented_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    answered_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    self_rating: Mapped[Optional[AttemptRating]] = mapped_column(
        SAEnum(AttemptRating, native_enum=False)
    )
    confidence: Mapped[Optional[int]] = mapped_column(Integer)
    seconds_taken: Mapped[Optional[float]] = mapped_column(Float)

    session: Mapped[MockSession] = relationship(back_populates="attempts")


# ============================================================
# Knowledge graph + spaced repetition (Turn 5)
# ============================================================

class RelatedQuestion(Base):
    """Directed link from question A to question B. Symmetric relations should
    be inserted twice (a->b and b->a) so simple lookup-by-A queries work."""

    __tablename__ = "related_questions"

    question_id_a: Mapped[int] = mapped_column(
        ForeignKey("questions.id", ondelete="CASCADE"), primary_key=True
    )
    question_id_b: Mapped[int] = mapped_column(
        ForeignKey("questions.id", ondelete="CASCADE"), primary_key=True
    )
    relation: Mapped[RelationKind] = mapped_column(
        SAEnum(RelationKind, native_enum=False),
        default=RelationKind.RELATED,
        nullable=False,
    )
    weight: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class SpacedRepetition(Base):
    """SM-2 style state per question. Populated when the user rates an
    attempt as Correct/Partial/Wrong in mock mode."""

    __tablename__ = "spaced_repetition"

    question_id: Mapped[int] = mapped_column(
        ForeignKey("questions.id", ondelete="CASCADE"), primary_key=True
    )
    ease_factor:      Mapped[float] = mapped_column(Float,   default=2.5, nullable=False)
    interval_days:    Mapped[int]   = mapped_column(Integer, default=0,   nullable=False)
    repetition_count: Mapped[int]   = mapped_column(Integer, default=0,   nullable=False)
    last_grade:       Mapped[Optional[int]]      = mapped_column(Integer)
    next_review_at:   Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    last_reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
