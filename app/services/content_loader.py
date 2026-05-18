"""Load hand-curated YAML content into the DB.

# Convention: for `section: software-engineer`, topic slugs are prefixed with
# `os-`, `dbms-`, or `net-` so the UI can bucket them into OS / DBMS / Networks groups.

YAML schema (one file per topic):

    section: software-engineer       # section slug (must already exist)
    topic:
      slug: operating-systems
      name: Operating Systems
      description: OS fundamentals
      sort_order: 10

    questions:
      - slug: process-vs-thread
        title: Difference between a process and a thread
        difficulty: easy             # easy | medium | hard
        tags: [processes, threads]
        companies: [amazon, google]
        body: |                      # optional - context/scenario
          Markdown body for the question.
        follow_ups:
          - What is a green thread?
        answer:
          hint: Think about memory ownership.
          brief: |
            Required markdown answer.
          deep: |                    # optional deeper explanation
            Detailed markdown.
          code_snippets:
            - language: java
              caption: Threads in Java
              code: |
                Thread t = new Thread(...);
          diagram: |                  # optional ascii/mermaid
            [Process A] --> [Thread 1, Thread 2]

    resources:                       # optional external link cards
      - title: OS Concepts (Wikipedia)
        url: https://en.wikipedia.org/wiki/Operating_system
        description: Overview of OS responsibilities.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Difficulty, Frequency, RelationKind, ResourceRef
from app.logging_setup import get_logger
from app.repositories import answers as answers_repo
from app.repositories import questions as questions_repo
from app.repositories import related as related_repo
from app.repositories import sections as sections_repo
from app.repositories import topics as topics_repo
from app.utils.slug import slugify

log = get_logger(__name__)


@dataclass
class LoadReport:
    files: int = 0
    sections_seen: set[str] = None  # type: ignore[assignment]
    topics_upserted: int = 0
    questions_upserted: int = 0
    answers_upserted: int = 0
    resources_upserted: int = 0
    relations_upserted: int = 0
    skipped: list[str] = None  # type: ignore[assignment]
    # Non-fatal advisories that don't block the upsert but should be
    # logged after seeding (e.g. same-slug-across-topics collisions).
    warnings: list[str] = None  # type: ignore[assignment]
    # Deferred related_to entries to resolve after all files load.
    # Each entry: (from_question_id, target_slug_spec, relation_kind, weight)
    # target_slug_spec is "section_slug/topic_slug/question_slug" or
    # "topic_slug/question_slug" (same section assumed) or just
    # "question_slug" (same topic assumed).
    pending_relations: list[tuple[int, str, RelationKind, float, str]] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.sections_seen is None:
            self.sections_seen = set()
        if self.skipped is None:
            self.skipped = []
        if self.warnings is None:
            self.warnings = []
        if self.pending_relations is None:
            self.pending_relations = []


def iter_yaml_files(content_root: Path) -> list[Path]:
    return sorted(p for p in content_root.rglob("*.yaml") if p.is_file())


async def load_file(session: AsyncSession, path: Path, report: LoadReport) -> None:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        report.skipped.append(f"{path}: not a dict at top level")
        return

    section_slug = raw.get("section")
    topic_block = raw.get("topic") or {}
    questions = raw.get("questions") or []
    resources = raw.get("resources") or []

    if not section_slug:
        report.skipped.append(f"{path}: missing 'section' slug")
        return

    section = await sections_repo.get_by_slug(session, section_slug)
    if section is None:
        report.skipped.append(f"{path}: section '{section_slug}' not seeded yet")
        return
    report.sections_seen.add(section_slug)

    topic_slug = topic_block.get("slug") or slugify(topic_block.get("name") or path.stem)
    topic_name = topic_block.get("name") or topic_slug.replace("-", " ").title()
    topic = await topics_repo.upsert(
        session,
        section_id=section.id,
        slug=topic_slug,
        name=topic_name,
        description=topic_block.get("description"),
        sort_order=int(topic_block.get("sort_order", 100)),
    )
    report.topics_upserted += 1

    for idx, q_block in enumerate(questions, start=1):
        title = q_block.get("title")
        if not title:
            report.skipped.append(f"{path}: question #{idx} missing title")
            continue
        q_slug = q_block.get("slug") or slugify(title, max_length=160)
        try:
            difficulty = Difficulty((q_block.get("difficulty") or "medium").lower())
        except ValueError:
            difficulty = Difficulty.MEDIUM
        try:
            freq = Frequency((q_block.get("frequency") or "medium").lower())
        except ValueError:
            freq = Frequency.MEDIUM

        # Advisory: same slug used in another topic is the #1 source of
        # accidental duplication. Don't skip the upsert (legitimate cases
        # exist, e.g. a stub + canonical intentionally sharing a slug),
        # but surface it loudly so a human can decide.
        other_topic_id = await questions_repo.find_other_topic_with_slug(
            session, slug=q_slug, exclude_topic_id=topic.id
        )
        if other_topic_id is not None:
            report.warnings.append(
                f"WARN: question slug '{q_slug}' already used in "
                f"topic_id={other_topic_id} (current topic: {topic.id}). "
                f"May cause dedup confusion."
            )

        question = await questions_repo.upsert(
            session,
            topic_id=topic.id,
            slug=q_slug,
            title=title,
            body=q_block.get("body"),
            difficulty=difficulty,
            tags=list(q_block.get("tags") or []),
            follow_ups=list(q_block.get("follow_ups") or []),
            companies=[c.lower() for c in (q_block.get("companies") or [])],
            source_repo=q_block.get("source_repo"),
            source_url=q_block.get("source_url"),
            source_section=q_block.get("source_section"),
            sort_order=int(q_block.get("sort_order", idx * 10)),
            frequency=freq,
            quality_score=float(q_block.get("quality_score", 50)),
            clarity_score=float(q_block.get("clarity_score", 50)),
            interview_relevance=float(q_block.get("interview_relevance", 50)),
        )
        report.questions_upserted += 1

        ans_block = q_block.get("answer")
        if ans_block:
            brief = ans_block.get("brief") or ""
            if not brief.strip():
                report.skipped.append(f"{path}: question '{q_slug}' has empty answer.brief")
                continue
            await answers_repo.upsert(
                session,
                question_id=question.id,
                hint=ans_block.get("hint"),
                brief=brief,
                deep=ans_block.get("deep"),
                code_snippets=list(ans_block.get("code_snippets") or []),
                diagram=ans_block.get("diagram"),
                common_mistakes=ans_block.get("common_mistakes"),
                real_world_examples=ans_block.get("real_world_examples"),
                tradeoffs=ans_block.get("tradeoffs"),
                related_concepts=list(ans_block.get("related_concepts") or []),
            )
            report.answers_upserted += 1

        # Defer related_to until after all files have loaded — that way
        # cross-file references resolve cleanly regardless of file order.
        related_to = q_block.get("related_to") or []
        if related_to:
            # Wipe existing outbound links from this question; we re-create
            # them from the YAML's current state.
            await related_repo.clear_links_from(session, question.id)
        for r in related_to:
            if isinstance(r, str):
                spec = r
                rel = RelationKind.RELATED
                weight = 1.0
            elif isinstance(r, dict):
                spec = r.get("slug") or r.get("target")
                if not spec:
                    continue
                try:
                    rel = RelationKind((r.get("relation") or "related").lower())
                except ValueError:
                    rel = RelationKind.RELATED
                weight = float(r.get("weight", 1.0))
            else:
                continue
            report.pending_relations.append(
                (question.id, spec, rel, weight, f"{section_slug}/{topic_slug}")
            )

    # Topic-level resource refs — delete-and-recreate for idempotence
    # (YAML is source of truth; the list per topic is small)
    if resources is not None:  # an empty list also wipes existing
        from sqlalchemy import delete

        await session.execute(
            delete(ResourceRef).where(ResourceRef.topic_id == topic.id)
        )
        for r in resources:
            title = r.get("title")
            url = r.get("url")
            if not (title and url):
                continue
            session.add(
                ResourceRef(
                    section_id=section.id,
                    topic_id=topic.id,
                    title=title,
                    url=url,
                    description=r.get("description"),
                    source_repo=r.get("source_repo"),
                    sort_order=int(r.get("sort_order", 100)),
                )
            )
            report.resources_upserted += 1


async def _resolve_pending_relations(
    session: AsyncSession, report: LoadReport
) -> None:
    """Resolve the `related_to` slug specs collected during load_file.

    Accepted specs (slash-separated, parsed right-to-left):
      "section/topic/question"   - fully qualified
      "topic/question"            - same section as the source
      "question"                  - same topic as the source
    """
    from sqlalchemy import select

    from app.db.models import Question, Section, Topic

    for from_id, spec, relation, weight, default_loc in report.pending_relations:
        parts = spec.strip().strip("/").split("/")
        if len(parts) == 1:
            # same topic as source: derive topic+section from default_loc
            sec_slug, top_slug = default_loc.split("/")
            q_slug = parts[0]
        elif len(parts) == 2:
            sec_slug = default_loc.split("/")[0]
            top_slug, q_slug = parts
        elif len(parts) == 3:
            sec_slug, top_slug, q_slug = parts
        else:
            report.skipped.append(
                f"related_to: malformed spec '{spec}' from q#{from_id}"
            )
            continue

        stmt = (
            select(Question.id)
            .join(Topic, Topic.id == Question.topic_id)
            .join(Section, Section.id == Topic.section_id)
            .where(
                Section.slug == sec_slug,
                Topic.slug == top_slug,
                Question.slug == q_slug,
            )
        )
        target_id = (await session.execute(stmt)).scalar_one_or_none()
        if target_id is None:
            report.skipped.append(
                f"related_to: target not found "
                f"'{sec_slug}/{top_slug}/{q_slug}' (from q#{from_id})"
            )
            continue

        from app.repositories import related as related_repo

        await related_repo.upsert_link(
            session, from_id=from_id, to_id=target_id,
            relation=relation, weight=weight,
        )
        report.relations_upserted += 1


async def load_all(session: AsyncSession, content_root: Path) -> LoadReport:
    report = LoadReport()
    files = iter_yaml_files(content_root)
    for path in files:
        report.files += 1
        try:
            await load_file(session, path, report)
        except Exception as e:  # noqa: BLE001
            log.exception("yaml_load_failed", file=str(path))
            report.skipped.append(f"{path}: {type(e).__name__}: {e}")
    # Second pass: resolve cross-question relations now that every
    # question's id is known.
    await _resolve_pending_relations(session, report)
    return report
