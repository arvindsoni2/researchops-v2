# CLAUDE.md — ResearchOps v2 Build Guide

This file is the **standing instructions for Claude Code** working on this repo. Read this first on every session. The PRD (`01_PRD_ResearchOps_v2.md`) and Design doc (`02_Design_ResearchOps_v2.md`) are the authoritative sources of *what* and *why*; this file is the source of *how* — conventions, file structure, do/don'ts, and the exact build sequence for the first pass.

The user's intent: **build the full project in one pass**, then iterate.

---

## 0. Identity and scope

- **Project name:** ResearchOps v2
- **Owner:** Arvind Soni (single user)
- **Location:** `/home/asoni/Downloads/Assignment/researchops-v2`
- **Language:** Python 3.11+
- **Project manager:** uv (`pyproject.toml`)
- **Target OS:** Fedora 40+ on HP ZBook Firefly 15 G7 (also works on Ubuntu)
- **Predecessor:** `researchops-v1-archived` (do not reference v1 code; v2 is a clean redesign)

---

## 1. The two documents you must read before coding

1. `01_PRD_ResearchOps_v2.md` — problem, goals, scope, constraints, acceptance criteria.
2. `02_Design_ResearchOps_v2.md` — architecture, data model, ranking, SQLite schema, folder structure.

If anything in this `CLAUDE.md` contradicts those docs, the docs win and you should flag the contradiction before proceeding.

---

## 2. Architectural ground rules (non-negotiable)

1. **Linear 8-step pipeline.** Do not introduce a graph/DAG abstraction (no LangGraph, no CrewAI, no AutoGen). The Design doc §2.1 specifies the steps. Follow them in order.
2. **Local-only infrastructure.** No GitHub Actions, no cloud schedulers, no Docker images for deployment. The dispatcher runs from local cron.
3. **One LLM per layer, by interface.** Source vetting and item scoring use Ollama (local). Synthesis uses the Anthropic API (Claude Haiku). Both go through an `LLMClient` interface — never call the underlying SDKs directly from pipeline code.
4. **Deterministic where possible.** Of the five ranking sub-scores, only `relevance` uses an LLM. Authority, engagement, recency, novelty are all computed from raw signals. Do not let the LLM judge anything that can be computed.
5. **Pydantic v2 everywhere.** `Topic`, `Source`, `ResearchItem`, `RunLog` — all Pydantic models. No raw dicts crossing module boundaries.
6. **No hardcoded credentials, ever.** Everything sensitive in `.env`. Validation via `pydantic-settings`. Fail fast at startup with a clear message.
7. **Markdown is the default output format.** HTML is rendered *from* markdown via `markdown-it-py`, not authored separately.
8. **Email path is Gmail SMTP.** Do not introduce Resend, Brevo, SendGrid, or any other email SaaS.

---

## 3. Stack pins

```
Python:             3.11+ (use 3.12 if available on Fedora)
Project manager:    uv
Dependency lock:    uv.lock (commit it)

# Core libraries (use latest stable at install time unless pinned in pyproject.toml)
pydantic            ^2.7
pydantic-settings   ^2.3
httpx               ^0.27
asyncio             stdlib
click               ^8.1                # CLI
croniter            ^2.0                # cron schedule parsing
jinja2              ^3.1
markdown-it-py      ^3.0
selectolax          ^0.3                # HTML parsing (faster than BeautifulSoup)
sentence-transformers ^3.0              # novelty embeddings (all-MiniLM-L6-v2)
sqlite-utils        ^3.36               # convenience over stdlib sqlite3
ollama              ^0.3                # Python client for local Ollama
anthropic           latest              # cloud LLM for synthesis
respx               dev-only            # HTTP mocking in tests
pytest              ^8.0
pytest-asyncio      ^0.23
ruff                ^0.5                # lint + format
mypy                ^1.10
pre-commit          ^3.7
gitleaks            via pre-commit hook

# Pinned model strings (write to .env.example)
ANTHROPIC_MODEL=claude-haiku-4-5-20251001
OLLAMA_MODEL=qwen3.5:4b-instruct-q4_K_M
```

If a pin proves wrong at install time (e.g. a package was renamed), update `pyproject.toml`, note the change in a code comment, and continue. Do not block on it.

---

## 4. File-by-file build order

Build in this order. Don't move on until the previous file is syntactically valid and (where applicable) has its tests passing.

### 4.1 Project skeleton
1. `pyproject.toml` — uv project, dependencies, ruff and mypy config, pytest config.
2. `.gitignore` — `.env`, `researchops.db`, `runs/`, `logs/`, `backups/`, `__pycache__/`, `.venv/`, `*.egg-info`, `.pytest_cache/`, `.ruff_cache/`, `.mypy_cache/`.
3. `.env.example` — exact contents from Design §4.1. No real values.
4. `.pre-commit-config.yaml` — ruff (lint + format), gitleaks, end-of-file-fixer, trailing-whitespace.
5. `Makefile` — targets: `setup`, `test`, `lint`, `format`, `run`, `run-topic`, `install-cron`, `backup-db`, `clean`.
6. `README.md` — concise: what it is, install steps, "where do I add a topic", how to debug.

### 4.2 Core infrastructure
7. `src/researchops/__init__.py` — package metadata only.
8. `src/researchops/config.py` — `Settings(BaseSettings)` reading `.env`. All env vars from Design §4.1. Required vs. optional explicitly typed. Validate that `OLLAMA_HOST` is reachable on app start (warn, don't crash, in case Ollama is down).
9. `src/researchops/logging_config.py` — structured logging to stdout. INFO default, DEBUG when `LOG_LEVEL=DEBUG`. JSON format when running under cron, human-readable otherwise (detect via `sys.stdout.isatty()`).
10. `src/researchops/models.py` — all Pydantic models from Design §3.1.
11. `src/researchops/memory.py` — SQLite layer. Methods: `init_schema()`, `mark_seen()`, `is_seen()`, `record_run()`, `last_success(topic_slug)`, `today_cost_pence()`, `add_cost(run_id, pence, provider)`, `cache_sources()`, `get_cached_sources()`. Use stdlib `sqlite3` with a thin wrapper, not an ORM.

### 4.3 Topic + scheduling
12. `src/researchops/topic_loader.py` — read `topics/*.md`, parse YAML front-matter + body, return `Topic` objects. Body is split into `brief`, `areas_of_interest` (list), `avoid` (list) by `# Brief`, `# Areas of interest`, `# Avoid` headings. Robust to missing optional sections.
13. `src/researchops/dispatcher.py` — entry point invoked by cron. Logic exactly as Design §2.3. Use `croniter` to compute next-due times. File-lock via `fcntl.flock` on `researchops.lock`.

### 4.4 LLM clients (interfaces first)
14. `src/researchops/llm/__init__.py`
15. `src/researchops/llm/base.py` — `LLMClient` protocol with `complete(prompt, schema=None) -> dict | str`.
16. `src/researchops/llm/ollama_client.py` — implements `LLMClient` using the `ollama` package. Supports JSON-schema validation with one retry on parse failure. Default `temperature=0` for scoring determinism.
17. `src/researchops/llm/anthropic_client.py` — implements `LLMClient` using the `anthropic` SDK. Records token usage. Computes cost in pence using the current Haiku pricing (constant at top of file, easy to update). After every call, calls `memory.add_cost(...)`.

### 4.5 Source layer
18. `src/researchops/fetchers/base.py` — `Fetcher` protocol with `async def fetch(query_hint: str, lookback_days: int) -> list[ResearchItem]`.
19. `src/researchops/fetchers/arxiv.py` — arXiv Atom API. Use `httpx` async.
20. `src/researchops/fetchers/github.py` — GitHub REST. Trending via search-with-stars filter; uses `GITHUB_TOKEN` if present. Returns repos.
21. `src/researchops/fetchers/hackernews.py` — Algolia HN search API.
22. `src/researchops/fetchers/reddit.py` — public JSON endpoints (no OAuth needed for read-only; if `REDDIT_CLIENT_ID` set, use OAuth for higher limits).
23. `src/researchops/fetchers/rss.py` — generic RSS/Atom via `feedparser`.
24. `src/researchops/fetchers/html.py` — last-resort scraper, `httpx` + `selectolax`. Honour `robots.txt` (use `urllib.robotparser`).
25. `src/researchops/discovery.py` — Source Discoverer (Design §2.2). Uses `httpx` + a search provider. For first pass, use **DuckDuckGo HTML endpoint** (no API key required) and parse with `selectolax`. Document this clearly and leave a TODO to swap in a proper search API later if needed.

### 4.6 Pipeline core
26. `src/researchops/scoring.py` — the ranking layer. Pure functions for authority, engagement, recency, novelty. LLM call only for relevance. Composite calculation. 100% test coverage required.
27. `src/researchops/budget.py` — enforces `MAX_SEARCH_QUERIES_PER_RUN`, `MAX_HAIKU_TOKENS_PER_RUN`, `DAILY_COST_CEILING_PENCE`. Raises `BudgetExceeded` exception which the dispatcher catches and reports. 100% test coverage required.
28. `src/researchops/synthesis.py` — Claude Haiku call. Strict prompt: "use only the provided context; do not add facts; output two paragraphs in markdown."
29. `src/researchops/render.py` — Jinja2 renderer. Loads templates from `templates/`. Renders markdown by default; runs markdown through `markdown-it-py` with an inline-CSS stylesheet for HTML output.
30. `src/researchops/mailer.py` — Gmail SMTP. `smtplib.SMTP_SSL` to `smtp.gmail.com:465`. Multipart message. From and To both the user's Gmail. Subject: `ResearchOps — {topic.title} — {date}`. Failure case: write to log and re-raise; dispatcher will send a separate plaintext failure email.
31. `src/researchops/orchestrator.py` — the 8-step pipeline as a single class with a `run(topic: Topic) -> RunLog` method. Each step is a private method. Step boundaries log timing.

### 4.7 CLI
32. `src/researchops/cli.py` — Click commands per Design §2.4 (`run`, `run --all`, `list`, `test-topic`, `cost`, `budget`, `db-init`, `db-backup`).
33. `src/researchops/__main__.py` — `from .cli import cli; cli()` — enables `python -m researchops`.

### 4.8 Templates
34. `templates/digest.md.j2` — three-tier digest exactly as Design §1.3.
35. `templates/digest.html.j2` — wrap rendered markdown in minimal inline-CSS for email.
36. `templates/failure.txt.j2` — plaintext failure email per Design §1.5.

### 4.9 Tests
37. `tests/unit/test_scoring.py` — every sub-score function, with edge cases (item with no `published_at`, no engagement signal, etc.).
38. `tests/unit/test_budget.py` — all three caps, plus the daily-ceiling-met-mid-day case.
39. `tests/unit/test_topic_loader.py` — fixture topics, including malformed ones.
40. `tests/contract/test_fetchers.py` — one test per fetcher using `respx` and a recorded fixture.
41. `tests/integration/test_pipeline.py` — full orchestrator run with mocked LLMs and mocked SMTP.

### 4.10 Scripts
42. `scripts/install-cron.sh` — idempotent: checks if the cron line exists, adds it if not. Uses `crontab -l | grep -F '...' || (crontab -l; echo '...') | crontab -`.
43. `scripts/backup-db.sh` — `sqlite3 researchops.db ".backup backups/researchops-$(date +%F).db"`. Keeps last 14.

### 4.11 Topic fixtures
44. `topics/ai-agents-trending.md` — exactly the example in Design §1.2.
45. `topics/arxiv-foundational.md` — for the foundational-papers example.
46. `topics/uk-public-sector-tech.md` — a non-AI topic to validate G1 in the PRD (e.g. UK gov digital, NHS digital, central-gov tech tenders).

---

## 5. Conventions

### 5.1 Naming
- Modules: `snake_case.py`
- Classes: `PascalCase`
- Functions / variables: `snake_case`
- Constants: `UPPER_SNAKE_CASE`
- Pydantic models: nouns (`Topic`, `Source`, `ResearchItem`, `RunLog`)
- Async functions: prefix `async def` — no `_async` suffix convention

### 5.2 Type hints
- Every public function has full type hints.
- `from __future__ import annotations` at the top of every module for forward refs.
- Use `|` union syntax (Python 3.10+), not `Union[...]`.

### 5.3 Error handling
- Custom exceptions in `src/researchops/exceptions.py`: `BudgetExceeded`, `FetcherError`, `LLMError`, `ConfigError`.
- The orchestrator catches per-step exceptions and produces a `RunLog` with `status="partial"` or `status="failed"`. It never crashes the dispatcher.
- The dispatcher catches everything from the orchestrator and writes a failure log + sends a failure email.

### 5.4 Logging
- Use the `logging` module via `logging_config.get_logger(__name__)`.
- Log at INFO for step boundaries, DEBUG for per-item detail, WARNING for recoverable issues, ERROR for failures.
- Never log secrets. The `config.Settings` model uses `SecretStr` for sensitive fields, which redacts on `repr`.

### 5.5 Async vs sync
- All HTTP I/O is async (`httpx.AsyncClient`).
- LLM calls are sync (Ollama and Anthropic clients are both sync-friendly; not worth the complexity of async for this volume).
- SQLite calls are sync.
- Orchestrator is sync; uses `asyncio.run()` only for the Collector Pool step.

### 5.6 Comments
- Comment *why*, not *what*. The code already says what.
- TODOs always include a brief reason and your initials: `# TODO(claude): swap to a real search API when DuckDuckGo rate-limits us`.

---

## 6. Things to absolutely NOT do

- **Do not invent new sources or features beyond the PRD.** If something feels missing, flag it; do not silently add it.
- **Do not call the Anthropic API from anywhere except `llm/anthropic_client.py`.** All API calls go through the interface.
- **Do not call Ollama from anywhere except `llm/ollama_client.py`.**
- **Do not commit `.env`, `researchops.db`, anything in `runs/`, `logs/`, `backups/`.** `.gitignore` should cover them; double-check before committing.
- **Do not introduce a web UI, REST API, or chat interface.** Explicitly out of scope.
- **Do not parallelise topic runs.** Sequential. One Ollama process, one CPU box.
- **Do not log token counts or costs into the digest body.** They live in the digest *footer* and in `runs/`.
- **Do not silently retry an LLM call more than once.** One retry on parse failure with a stricter prompt; otherwise fail the step.
- **Do not import from `tests/` into `src/`.** Never. The other direction only.
- **Do not bypass the budget caps.** If a run would exceed a cap, abort the step cleanly and record `status="partial"`.

---

## 7. Build flow for the first pass

The user wants the whole project in one go. Here's the sequence:

1. **Read both docs first.** Confirm you understand them; flag anything unclear before coding.
2. **Create the skeleton** (§4.1 above): `pyproject.toml`, `.gitignore`, `.env.example`, `.pre-commit-config.yaml`, `Makefile`, `README.md`.
3. **Build core infrastructure** (§4.2): config, logging, models, memory.
4. **Build topic loader + dispatcher** (§4.3).
5. **Build LLM clients** (§4.4).
6. **Build fetchers and discovery** (§4.5).
7. **Build pipeline core** (§4.6).
8. **Build CLI** (§4.7).
9. **Write templates** (§4.8).
10. **Write tests** (§4.9). Run them. They should pass before moving on.
11. **Write scripts and topic fixtures** (§4.10, §4.11).
12. **Run `make setup`, then `make test`, then `make lint`.** Everything green.
13. **Run `python -m researchops list`** to verify topics load.
14. **Run `python -m researchops test-topic ai-agents-trending`** as a smoke test (will require Ollama running locally and `ANTHROPIC_API_KEY` set — guard appropriately).
15. **Print final summary** of files created, tests passing, what the user needs to do next (set env vars, install Ollama, install cron).

---

## 8. What "done" looks like for the first pass

- [ ] All files in §4 exist and are syntactically valid.
- [ ] `make test` passes.
- [ ] `make lint` passes (ruff clean, mypy clean for `src/researchops/`).
- [ ] `.env.example` documents every required env var.
- [ ] `README.md` explains: install, set env vars, install Ollama and pull the model, install cron via `scripts/install-cron.sh`, drop a topic file in `topics/`, wait for a digest.
- [ ] Three topic files in `topics/`, including one non-AI topic.
- [ ] `python -m researchops list` works without errors.
- [ ] No secrets, no `researchops.db`, no `runs/` content committed.
- [ ] A clear post-build message to the user listing the manual steps remaining (Ollama install, model pull, Gmail app password generation, cron installation).

---

## 9. After the first pass

Expect iteration. Likely areas:
- Ranking weights tuning per topic (data-driven, after a week of real digests).
- Adding a fetcher for a source the user mentions later.
- Switching local model from Qwen 3.5 4B to 8B if relevance scoring underperforms.
- Adjusting digest tier thresholds.

Do **not** preemptively build for these. Wait for the user to ask.

---

## 10. When you're unsure

Ask before guessing. Reasonable questions to surface back to the user:
- "I notice X in the design doc but Y feels more idiomatic — should I deviate?"
- "Library Z appears to have been renamed since the doc was written — proceed with the new name?"
- "Test case for edge case A — what's the expected behaviour?"

Do not silently make architectural decisions that weren't in the docs.
