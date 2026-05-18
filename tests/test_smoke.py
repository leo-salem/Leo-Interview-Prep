"""Smoke tests against the live Docker stack.

Run with the stack up:
    docker compose up -d
    docker compose exec -T api pytest tests/ -v --tb=short
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.asyncio


async def test_home_ok(client):
    r = await client.get("/")
    assert r.status_code == 200


async def test_section_software_engineer_ok(client):
    r = await client.get("/section/software-engineer")
    assert r.status_code == 200


async def test_search_jvm_returns_jvm_in_body(client):
    r = await client.get("/search", params={"q": "jvm"})
    assert r.status_code == 200
    assert "jvm" in r.text.lower()


async def test_progress_ok(client):
    r = await client.get("/progress")
    assert r.status_code == 200


async def test_mock_ok(client):
    r = await client.get("/mock")
    assert r.status_code == 200


async def test_reveal_answer_post_ok(client):
    # Question id 1 should exist after the seed importer runs.
    r = await client.post("/q/1/reveal/answer")
    assert r.status_code == 200


async def test_bookmarks_ok(client):
    r = await client.get("/bookmarks")
    assert r.status_code == 200


async def test_search_empty_results_does_not_crash(client):
    # Anti-regression: search must render gracefully when nothing matches.
    r = await client.get("/search", params={"q": "fakeunlikelytermxyzzy"})
    assert r.status_code == 200
