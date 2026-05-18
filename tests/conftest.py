"""Shared pytest fixtures for live-stack smoke tests.

These tests assume the Docker stack is up and the FastAPI app is reachable
on http://localhost:8001 (the api container's published port from
docker-compose.yml). They intentionally hit the running app over HTTP
instead of using FastAPI's TestClient so the full async stack
(asyncpg, lifespan handlers, etc.) is exercised end-to-end.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator

import httpx
import pytest
import pytest_asyncio

BASE_URL = os.environ.get("INTERVIEW_PREP_BASE_URL", "http://localhost:8001")

# Default every async test to use the asyncio backend.
pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    """Yield an httpx.AsyncClient bound to the live api container."""
    async with httpx.AsyncClient(
        base_url=BASE_URL,
        timeout=httpx.Timeout(10.0, connect=5.0),
        follow_redirects=True,
    ) as ac:
        yield ac
