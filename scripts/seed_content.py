"""Idempotent content seeder.

1. Upserts the 8 top-level Sections.
2. Loads every YAML file under ./content/ into Topics + Questions + Answers
   + ResourceRefs via app.services.content_loader.

Run inside the api container:
    docker compose exec api python -m scripts.seed_content
"""
from __future__ import annotations

import asyncio
from pathlib import Path

from app.db.session import session_scope
from app.logging_setup import configure_logging, get_logger
from app.repositories import sections as sections_repo
from app.services.content_loader import load_all

log = get_logger(__name__)


SECTIONS = [
    ("software-engineer",   "Software Engineer",          "Core SE fundamentals: OS, DBMS, networks, concurrency.", "[SE]", 10),
    ("backend-engineer",    "Backend Engineer",           "REST, auth, caching, queues, deployment.",                "[BE]", 20),
    ("java-developer",      "Java Developer",             "Core Java, JVM, collections, Spring stack.",              "[JV]", 30),
    ("system-design",       "System Design",              "Scalability, sharding, CAP, real-world designs.",         "[SD]", 40),
    ("low-level-design",    "Low-Level Design",           "SOLID, design patterns, OO problems.",                    "[LLD]", 50),
    ("compilers",           "Compilers & Language Impl",  "Lexing, parsing, semantics, IR, optimization, codegen, JIT.", "[CMP]", 55),
    ("behavioral",          "Behavioral Interviews",      "STAR-format prompts: leadership, conflict, ownership.",   "[BH]", 60),
    ("production-incidents","Production Incidents & Debugging", "Real incident-investigation interviews: symptoms, methodology, root cause.", "[INC]", 65),
    ("dsa",                 "DSA / LeetCode Patterns",    "Patterns: arrays, strings, two-pointer, DP, graphs.",     "[DSA]", 70),
    ("company",             "Company-Specific Prep",      "Amazon, Google, Meta, Stripe, OpenAI, etc.",              "[CO]", 80),
]


async def main() -> None:
    configure_logging()
    # Phase 1: sections
    async with session_scope() as session:
        for slug, name, desc, icon, order in SECTIONS:
            await sections_repo.upsert(
                session, slug=slug, name=name, description=desc, icon=icon, sort_order=order
            )
    log.info("seed_sections_complete", count=len(SECTIONS))

    # Phase 2: YAML content
    content_root = Path(__file__).resolve().parent.parent / "content"
    if not content_root.exists():
        log.warning("content_dir_missing", path=str(content_root))
        return

    async with session_scope() as session:
        report = await load_all(session, content_root)
    log.info(
        "seed_content_complete",
        files=report.files,
        sections_seen=len(report.sections_seen),
        topics=report.topics_upserted,
        questions=report.questions_upserted,
        answers=report.answers_upserted,
        resources=report.resources_upserted,
        skipped=len(report.skipped),
        warnings=len(report.warnings),
    )
    if report.skipped:
        for msg in report.skipped[:20]:
            log.warning("seed_skip", message=msg)
    if report.warnings:
        for msg in report.warnings[:40]:
            log.warning("seed_warning", message=msg)


if __name__ == "__main__":
    asyncio.run(main())
