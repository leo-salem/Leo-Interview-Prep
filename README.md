# Interview Prep

A local-first interview preparation platform. Browse topics, open questions, think first, reveal the answer when you're ready, track your progress.

Not a coding judge. Not a LeetCode clone. Not a chatbot. A clean place to study, fully offline, no AI calls.

## What it is

- **1,026 sourced questions** across **114 topics** in **10 sections** — every question paraphrased from a citeable public source (Wikipedia, Google SRE book, Stripe / AWS engineering blogs, LeetCode, Crafting Interpreters, JCiP, etc.)
- **Progressive reveal** per question: hint → short answer → deep explanation → common mistakes → real-world examples → tradeoffs → follow-ups → related concepts
- **No typing required**: passive-learning friendly, optimized for long study sessions
- **No AI at runtime**: zero `anthropic` / `openai` / `langchain` deps. Search is `pg_trgm` trigram similarity; dedup is SHA-256 normalized-title + trigram fuzzy
- **HTMX dashboard** for browsing, search, filters, progress tracking, mock interviews, bookmarks, notes

## Sections

| Section | Topics | Questions |
|---|---|---|
| Software Engineer (OS / DBMS / Networks grouped in UI) | 13 | 122 |
| Backend Engineer | 10 | 91 |
| Java Developer | 15 | 143 |
| System Design | 31 | 244 |
| Low-Level Design | 2 | 15 |
| Compilers & Language Implementation | 10 | 100 |
| Behavioral Interviews | 7 | 67 |
| Production Incidents & Debugging | 6 | 57 |
| DSA / LeetCode Patterns | 13 | 119 |
| Company-Specific Prep (Amazon, Stripe, Meta, Google, Datadog, OpenAI) | 7 | 68 |
| **Total** | **114** | **1,026** |

## Quick start

Prereqs: Docker Desktop running.

```
start.bat
```

That brings up Postgres + Redis + the API (port 8001), applies migrations, seeds sections + content, and opens http://localhost:8001 in your browser.

To stop everything: `stop.bat` (data persists in Docker volumes).

## Key features

- **Sourcing discipline**: every question has `source_repo` + `source_url` + `source_section`. ~78% of questions trace to a specific URL/chapter; the rest are behavioral prompts citing books or interview-report blogs.
- **Cross-reference stubs**: when a concept legitimately lives in multiple topics (e.g. caching strategies), the canonical home holds the full content and the secondary topic carries a thin `related_to:` stub. Loader warns on same-slug-across-topics so accidental duplicates surface early.
- **Dedup CI guard**: `tests/test_dedup.py` fails the build on any exact normalized-title collision between non-stub questions.
- **OS section grouping**: `/section/software-engineer` automatically buckets topics into Operating Systems / Databases / Computer Networks based on slug prefix — no schema change.
- **Question forensics**: dedicated topics for JVM heap-dump / thread-dump / async-profiler / JFR investigations and real production-incident walkthroughs (CPU spikes, memory leaks, DB deadlocks, cache stampedes, retry storms).
- **STAR-format behavioral** content with weak-vs-strong answer analysis, interviewer pressure follow-ups, and Amazon LP mapping.

## Stack

- FastAPI 0.115 + Uvicorn (async)
- SQLAlchemy 2 async + asyncpg + Postgres 16 (with `pg_trgm` extension for fuzzy search)
- Alembic migrations (currently at revision `0006`)
- Jinja2 + HTMX 1.9 (vendored locally, not from CDN)
- Pydantic 2 + structlog
- Docker Compose orchestration

## Folder structure

```
interview-prep/
├── docker-compose.yml + Dockerfile + pyproject.toml
├── alembic/versions/              # schema migrations 0001-0006
├── content/                       # 114 sourced YAML topic files
│   ├── software-engineer/         # OS split (7) + DBMS split (3) + Networks split (3)
│   ├── backend-engineer/
│   ├── java-developer/
│   ├── system-design/
│   ├── low-level-design/
│   ├── compilers/
│   ├── behavioral/
│   ├── production-incidents/
│   ├── dsa/
│   └── company/
├── scripts/
│   ├── seed_content.py            # idempotent YAML -> DB loader
│   └── check_duplicates.py        # exact + trigram dedup audit
├── tests/
│   ├── test_smoke.py              # 8 HTTP smoke tests
│   └── test_dedup.py              # CI dedup guard
└── app/
    ├── main.py                    # FastAPI app (589 lines, route refactor done)
    ├── api/routes/                # question_actions.py etc
    ├── db/                        # 12 models incl. Section, Topic, Question, Answer, Progress, Bookmark, Note, MockSession, RelatedQuestion, SpacedRepetition
    ├── repositories/
    ├── services/                  # content_loader, dedup
    ├── dashboard/                 # Jinja templates + static assets
    └── utils/
```

## Ports (different from job-hunter so you can run both)

- API: **8001**
- Postgres: **5434**
- Redis: **6381**

## Common commands

```
docker compose ps                                          # what's running
docker compose logs -f api                                 # tail api logs
docker compose exec api alembic current                    # schema version
docker compose exec api alembic upgrade head               # apply migrations
docker compose exec api python -m scripts.seed_content     # reseed content
docker compose exec api python -m scripts.check_duplicates --threshold 0.55 --cross-topic-only
docker compose exec api pytest tests/ -v                   # smoke + dedup tests
docker compose exec postgres psql -U ipuser -d interview_prep
```

## Adding content

YAML files under `content/<section-slug>/<topic-slug>.yaml`. Schema documented at the top of `app/services/content_loader.py`. Every question needs `source_repo` + `source_url` + `source_section`. The loader is idempotent — re-running `seed_content` only upserts changes.

## Design constraints (intentional)

- **No AI at runtime.** Everything offline. Search is trigram, scoring is deterministic.
- **No required typing.** Reveal flow is one-click; users think then click.
- **No chatbot.** No conversational agent, no "AI interviewer".
- **One canonical home per concept.** Duplicates become `related_to:` stubs; CI fails on real collisions.
