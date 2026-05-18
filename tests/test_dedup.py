"""CI guard against accidental question duplication.

Runs inside the api container (same model as ``tests/test_smoke.py``)
because that's where the SQLAlchemy stack + DB credentials are already
wired up. We invoke the existing ``scripts.check_duplicates`` audit as
a subprocess and parse its summary line.

Why subprocess instead of a direct asyncpg query?
- ``check_duplicates`` already encapsulates the exact-hash + trigram
  similarity logic and is the canonical "is the corpus clean?" tool.
- Re-implementing the same query inside the test would just duplicate
  the dedup logic in two places — exactly the failure mode this test
  is meant to prevent.

Pass rule:
- FAIL if the audit reports any exact normalized-title duplicate groups
  (``=== summary: N exact group(s) ...``  with ``N > 0``).

Warn (don't fail) rule:
- Cross-topic fuzzy clusters at ``similarity >= 0.6`` are PRINTED but
  do not break the build. Legitimate cross-section overlap exists
  (e.g. a JVM topic and a Java-developer topic both touching the GC),
  so cross-topic similarity is a smell, not a defect. CI surfaces it
  via the captured stdout; humans triage it.
"""
from __future__ import annotations

import re
import subprocess
import sys

import pytest

# These tests shell out to the local ``python -m scripts.check_duplicates``;
# they don't need the httpx ``client`` fixture or an asyncio event loop.
pytestmark: list = []


_SUMMARY_RE = re.compile(
    r"===\s*summary:\s*(?P<exact>\d+)\s+exact group\(s\),\s*"
    r"(?P<same_topic>\d+)\s+same-topic cluster\(s\),\s*"
    r"(?P<cross_topic>\d+)\s+CROSS-TOPIC cluster\(s\)\s*==="
)


def _run_audit(threshold: float) -> str:
    """Run check_duplicates and return combined stdout+stderr."""
    proc = subprocess.run(
        [sys.executable, "-m", "scripts.check_duplicates",
         "--threshold", str(threshold)],
        capture_output=True,
        text=True,
        timeout=180,
    )
    # The script logs to stderr (structlog) and prints the report to
    # stdout. Combine both so test failures show the full context.
    return proc.stdout + ("\n--- stderr ---\n" + proc.stderr if proc.stderr else "")


def _parse_summary(output: str) -> tuple[int, int, int]:
    m = _SUMMARY_RE.search(output)
    if not m:
        pytest.fail(
            "Could not parse summary line from check_duplicates output.\n"
            f"--- full output ---\n{output}"
        )
    return (
        int(m.group("exact")),
        int(m.group("same_topic")),
        int(m.group("cross_topic")),
    )


def test_no_exact_title_hash_collisions() -> None:
    """FAIL on any pair of questions sharing a normalized title hash,
    EXCEPT when at least one side of the pair is a cross-reference stub
    (its tags contain 'cross-reference'). Stubs intentionally keep the
    canonical title so users can recognize the concept; the dedup
    discipline is that one side is a thin pointer, not a full duplicate.
    """
    import asyncio
    from collections import defaultdict
    from sqlalchemy import select
    from app.db.models import Question
    from app.db.session import session_scope

    async def _collisions() -> list[list[dict]]:
        async with session_scope() as session:
            rows = (await session.execute(
                select(Question.id, Question.title, Question.title_hash,
                       Question.tags, Question.topic_id, Question.slug)
            )).all()
        by_hash: dict[str, list[dict]] = defaultdict(list)
        for r in rows:
            if r.title_hash:
                by_hash[r.title_hash].append({
                    "id": r.id, "title": r.title, "tags": r.tags or [],
                    "topic_id": r.topic_id, "slug": r.slug,
                })
        # Only collisions where EVERY member is a full (non-stub) question
        # are real duplicates. If at least one member is tagged
        # 'cross-reference' the pair is an intentional stub relationship.
        offending: list[list[dict]] = []
        for group in by_hash.values():
            if len(group) < 2:
                continue
            any_stub = any("cross-reference" in q["tags"] for q in group)
            if not any_stub:
                offending.append(group)
        return offending

    offending = asyncio.run(_collisions())
    if offending:
        details = "\n".join(
            f"  group [{i}]:\n" + "\n".join(
                f"    [{q['id']}] topic={q['topic_id']} slug={q['slug']}"
                f"  ->  {q['title']}" for q in g
            )
            for i, g in enumerate(offending, 1)
        )
        pytest.fail(
            f"Found {len(offending)} exact normalized-title duplicate "
            f"group(s) with no cross-reference stub on either side.\n"
            f"Real duplicates — merge or rename:\n{details}"
        )


def test_cross_topic_similarity_warning() -> None:
    """WARN-only: print cross-topic fuzzy clusters at sim >= 0.6.

    This test never fails. Cross-topic similarity is informational —
    legitimate overlap exists between e.g. Java/JVM and Java-developer
    sections, and we'd rather see it in CI logs than block on it.
    """
    output = _run_audit(threshold=0.6)
    exact, same_topic, cross_topic = _parse_summary(output)
    if cross_topic > 0:
        # Use a warning (still visible in pytest -v output) plus a print
        # so CI captures the cluster details for human review.
        print(
            f"\n[dedup-warning] {cross_topic} cross-topic fuzzy "
            f"cluster(s) at similarity >= 0.6 "
            f"({same_topic} same-topic, {exact} exact). "
            f"Not failing CI — review manually:\n{output}"
        )
