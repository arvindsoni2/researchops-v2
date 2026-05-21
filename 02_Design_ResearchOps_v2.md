# ResearchOps v2 — Design Document (System + UX)

**Author:** Arvind Soni
**Date:** 21 May 2026
**Status:** Final v1.0 — approved for build
**Companion to:** `01_PRD_ResearchOps_v2.md`
**Build instructions:** `CLAUDE.md` (project root)

This document covers (1) the user experience, (2) the system architecture, (3) data model and ranking, (4) configuration and secrets, and (5) test and rollout strategy.

---

## Part 1 — User Experience

### 1.1 The four touchpoints

The user interacts with ResearchOps at exactly four surfaces. Every other moving part is invisible.

| Touchpoint | When | What it looks like |
|------------|------|---------------------|
| **Topic file** | Defining a new topic | A markdown file in `topics/` with YAML front-matter |
| **Emailed digest** | At the scheduled time | A markdown email (or HTML for richer topics), in the user's Gmail inbox |
| **Archive folder** | Reviewing past output | `archive/YYYY-MM-DD/<topic-slug>.md`, git-versioned |
| **Run log** | Debugging | `runs/<topic-slug>/<timestamp>.json` — cost, items, ranking decisions |

### 1.2 Topic file format

A complete topic file is short by design.

```markdown
---
slug: ai-agents-trending
title: AI Agents — Trending Repos & Foundational Papers
schedule: "0 7 * * 1,3,5"        # cron: Mon/Wed/Fri 07:00 Europe/London
recipient: arvind@example.com
output_format: markdown          # markdown | html
max_items: 15
lookback_days: 7
ranking_weights:                 # optional override, defaults apply otherwise
  authority: 0.30
  engagement: 0.25
  recency: 0.20
  relevance: 0.20
  novelty: 0.05
---

# Brief

I want to track the AI agent ecosystem — frameworks, runtimes, protocols (MCP, A2A),
multi-agent orchestration patterns, and agent observability tooling. Skip pure LLM
training or RLHF research unless it directly changes how agents are built.

# Areas of interest

- Multi-agent orchestration frameworks (LangGraph, CrewAI, AutoGen and successors)
- Agent observability and evaluation (LangSmith, Langfuse, Arize, similar)
- MCP servers and clients gaining real adoption (not toy demos)
- Foundational arXiv papers with potential to reset assumptions

# Avoid

- Influencer threads with no underlying artefact
- Toy/portfolio repos under 100 stars unless from a known author
- Repackaged tutorial content
```

The brief and "areas of interest" sections are passed verbatim to the LLMs. They are the only natural-language steering the user provides.

### 1.3 The emailed digest

Structured so the user can decide in five seconds whether to read further.

```markdown
# ResearchOps — AI Agents — 21 May 2026

**3 must-read · 5 worth-reading · 4 quick-scan**
Run cost: £0.04 · Items considered: 142 · Sources vetted: 18

---

## 🔴 Must-read (top 3)

### 1. LangGraph 0.6 — durable execution with replayable state
**Score 92** · authority 30 · engagement 28 · recency 18 · relevance 16
[github.com/langchain-ai/langgraph · v0.6.0](https://...)

**What changed.** LangGraph 0.6 introduces persistent execution graphs that
survive process restarts; checkpoints are now first-class.

**Why it's getting attention.** 1.4k stars in 5 days; cited in two HN front-page
posts; matches a long-running production-deployment gap users had been hitting.

**Verify:** [Release notes](https://...) · [HN thread](https://...) · [X discussion](https://...)

---

## 🟡 Worth-reading (5)
### 4. "Sparse Mixture of Tool-Experts" — arXiv 2505.12345
...

## 🟢 Quick-scan (4)
...

---

## Sources vetted this run

| Source | Authority | Items pulled | Items shortlisted |
|--------|----------:|-------------:|------------------:|
| arxiv.org | 0.95 | 34 | 6 |
| github.com (trending) | 0.85 | 50 | 7 |
| huggingface.co/papers | 0.90 | 18 | 4 |
| news.ycombinator.com | 0.70 | 20 | 3 |
| ... | ... | ... | ... |
```

**Design choices in the digest:**

- **Three tiers.** Reduces decision fatigue. Thresholds (must-read ≥ 80, worth-reading 60–79, quick-scan 40–59) are tunable per topic.
- **Score breakdown visible.** Five sub-scores sum to the headline number; the user can audit any ranking.
- **"Verify" links on every claim.** Direct fix for the trust gap in v1.
- **Run footer.** Cost and item-count visible — a cost spike usually means too many web searches and is an early warning.

### 1.4 Adding, editing, removing a topic

Filesystem-based, no commands needed for the happy path:

- **Add** — drop a new file in `topics/`. The dispatcher picks it up on the next 5-minute tick.
- **Edit** — change the file. Next due run uses the new config.
- **Pause** — rename `topics/foo.md` → `topics/foo.md.paused`.
- **Remove** — delete the file. Archive is retained.

A small `researchops` CLI exists for manual operations (§2.7) but is not part of the daily flow.

### 1.5 Failure UX

When a run fails, the user gets a short plaintext email:

```
ResearchOps — run failed: ai-agents-trending

Run started:   2026-05-21 07:00 BST
Failed step:   source-vetting
Error:         arXiv API timeout after 3 retries (60s each)
Last success:  2026-05-19 07:00 BST

Full log: ~/Downloads/Assignment/researchops-v2/runs/ai-agents-trending/2026-05-21T07-00-00.json
```

No silent failures. The user always knows when something broke and where to look.

---

## Part 2 — System Architecture

### 2.1 Architecture overview

```
┌───────────────────────────────────────────────────────────────────────────┐
│                          LOCAL CRON (every 5 min)                         │
│                                                                           │
│    */5 * * * * /home/asoni/.../bin/python -m researchops.dispatcher       │
└────────────────────────────────┬──────────────────────────────────────────┘
                                 │
                                 ▼
┌───────────────────────────────────────────────────────────────────────────┐
│                              DISPATCHER                                   │
│  - Read all topics/*.md                                                   │
│  - Parse cron schedule of each topic                                      │
│  - Compare next-due time vs. last-success time in SQLite                  │
│  - For each due topic: enforce daily cost ceiling, then dispatch a Run    │
└────────────────────────────────┬──────────────────────────────────────────┘
                                 │ (one Run per due topic, sequential)
                                 ▼
┌───────────────────────────────────────────────────────────────────────────┐
│                          ORCHESTRATOR (per Run)                           │
│                                                                           │
│   ┌──────────────────────┐                                                │
│   │ 1. Source Discoverer │  web_search → Ollama authority check          │
│   │    (local LLM)       │  output: List<Source> with authority scores   │
│   └──────────┬───────────┘                                                │
│              ▼                                                            │
│   ┌──────────────────────┐                                                │
│   │ 2. Collector Pool    │  parallel fetchers: arXiv API, GitHub API,    │
│   │    (no LLM)          │  HTML scrape, RSS, HN/Reddit JSON             │
│   └──────────┬───────────┘  output: List<ResearchItem>                    │
│              ▼                                                            │
│   ┌──────────────────────┐                                                │
│   │ 3. Deduper + Filter  │  hash by URL + title; drop seen items;        │
│   │    (no LLM)          │  enforce `avoid` rules                         │
│   └──────────┬───────────┘                                                │
│              ▼                                                            │
│   ┌──────────────────────┐                                                │
│   │ 4. Scorer            │  Ollama (Qwen 3.5 4B) scores items on         │
│   │    (local LLM)       │  the 5-factor rubric (relevance LLM-judged,   │
│   │                      │  other 4 deterministic)                        │
│   └──────────┬───────────┘                                                │
│              ▼                                                            │
│   ┌──────────────────────┐                                                │
│   │ 5. Synthesiser       │  Claude Haiku writes "why it matters"          │
│   │    (Haiku, top-N)    │  for top-N items only — cost control           │
│   └──────────┬───────────┘                                                │
│              ▼                                                            │
│   ┌──────────────────────┐                                                │
│   │ 6. Renderer          │  Jinja2 → markdown; markdown-it-py for HTML;   │
│   │    (no LLM)          │  writes archive file                           │
│   └──────────┬───────────┘                                                │
│              ▼                                                            │
│   ┌──────────────────────┐                                                │
│   │ 7. Mailer            │  Gmail SMTP (smtplib + app password)           │
│   │    (no LLM)          │  multipart text/plain + text/html              │
│   └──────────┬───────────┘                                                │
│              ▼                                                            │
│   ┌──────────────────────┐                                                │
│   │ 8. Memory writer     │  SQLite: store seen items, run cost, scores    │
│   └──────────────────────┘                                                │
└───────────────────────────────────────────────────────────────────────────┘
```

The pipeline is **linear, not a graph**. v1's CrewAI role-based orchestration was harder to debug and harder to attribute cost across. We can re-introduce graph-style branching (LangGraph) later if branching logic becomes necessary.

### 2.2 Component responsibilities

**1. Source Discoverer.** Given the topic brief, perform a bounded web search (max `MAX_SEARCH_QUERIES_PER_RUN`) and ask the local LLM to classify each candidate domain on three axes: *authority* (academic > official > community > news > blog > forum), *primary content type* (paper, repo, post, release, video), and *fit to brief*. Outputs a `List[Source]` with authority score and a recommended fetch method (API endpoint if known, RSS feed if available, HTML scrape as last resort). Results cached per-topic for 24 hours to control cost.

**2. Collector Pool.** Fetch items concurrently using `asyncio` + `httpx`. Each source type has a dedicated fetcher implementing the `Fetcher` protocol:
- `ArxivFetcher` — arXiv API (atom feed)
- `GitHubFetcher` — GitHub REST API for trending repos, releases, search
- `RssFetcher` — generic RSS/Atom
- `HtmlFetcher` — last-resort scraper using `httpx` + `selectolax`
- `HackerNewsFetcher` — Algolia HN search API
- `RedditFetcher` — Reddit JSON endpoints (read-only, no auth required for public subs)

New source types added by implementing the `Fetcher` protocol. No LLM in this layer — fetchers return normalised `ResearchItem` objects only.

**3. Deduper + Filter.** Hash each item by `(canonical_url, title_normalised)`. Drop items already in the SQLite `seen_items` table for this topic. Drop items matching `avoid` regex rules from the topic file. Drop items older than `lookback_days`.

**4. Scorer.** Uses local Ollama (Qwen 3.5 4B Instruct, Q4 quant). For each surviving item, computes:
- *Authority* — from the vetted-source cache (deterministic)
- *Engagement* — source-native signal (stars/citations/upvotes) normalised 0–100 (deterministic)
- *Recency* — decay function from `published_at` (deterministic)
- *Relevance* — LLM judgment against the brief and areas-of-interest (LLM, JSON-schema validated)
- *Novelty* — inverse cosine similarity vs. items seen in last 30 days (deterministic, via SQLite + sentence embeddings)

Composite = weighted sum (defaults in §3.3). Only relevance hits the LLM; the other four are computed from raw signals — that is the "grounding" guarantee from PRD G3.

**5. Synthesiser.** Takes only top-N items (`max_items` from topic file) and asks Claude Haiku for two paragraphs — "what changed / why it matters" — grounded in fields already extracted (README excerpt, abstract, release notes). Explicit instruction: cite from the provided context only; do not add facts. This is the only cloud-LLM step and the dominant cost line.

**6. Renderer.** Jinja2 templates → markdown. If `output_format: html`, runs markdown through `markdown-it-py` with a minimal inline-CSS stylesheet for the email body (tables, code blocks, three-tier coloured headings).

**7. Mailer.** Python `smtplib.SMTP_SSL` to `smtp.gmail.com:465` with Gmail app password from env. Sends multipart `text/plain` + `text/html`. From and To are both the user's Gmail address (high-trust path — almost never lands in spam).

**8. Memory writer.** SQLite (`researchops.db`) with five tables: `topics`, `runs`, `seen_items`, `sources_cache`, `cost_ledger`. File-based, no external DB.

### 2.3 The dispatcher (cron entry point)

Single cron line on the ZBook:

```cron
*/5 * * * * cd /home/asoni/Downloads/Assignment/researchops-v2 && /home/asoni/Downloads/Assignment/researchops-v2/.venv/bin/python -m researchops.dispatcher >> logs/dispatcher.log 2>&1
```

Dispatcher logic:

```
1. Load .env (fail fast if any required value missing).
2. Acquire file lock (researchops.lock) — only one dispatcher runs at a time.
3. List topics/*.md (ignore *.paused).
4. For each topic:
     a. Parse YAML front-matter + cron schedule.
     b. Get last successful run time from SQLite.
     c. Compute "next due" from cron schedule using croniter.
     d. If next-due ≤ now, mark as eligible.
5. Check cost_ledger for today's spend. If ≥ DAILY_COST_CEILING_PENCE, skip all and email a budget warning.
6. For each eligible topic (sequential, not parallel — single-laptop):
     a. Run the orchestrator pipeline.
     b. On success: write archive + send email + update last-run.
     c. On failure: write run log with error, send failure email.
7. Release lock.
```

Lock prevents overlap if a run takes >5 minutes. Sequential execution keeps Ollama from competing with itself for CPU.

### 2.4 The `researchops` CLI (manual operations)

```
researchops run <topic-slug>          # run one topic now, ignoring schedule
researchops run --all                  # run every due topic now
researchops list                       # list topics with next-run time
researchops test-topic <slug>          # dry-run: fetch + score, no email
researchops cost                       # show last-30-day cost breakdown
researchops budget                     # show remaining budget today
researchops db-init                    # initialise SQLite schema
researchops db-backup                  # backup researchops.db to backups/
```

Not used in the daily flow. For debugging, manual catch-up runs, and cost inspection.

---

## Part 3 — Data Model and Ranking

### 3.1 Pydantic models (canonical types)

```python
# All models are Pydantic v2. Final code may add validators and defaults.

class Topic(BaseModel):
    slug: str
    title: str
    brief: str                    # markdown body
    areas_of_interest: list[str]
    avoid: list[str]
    schedule: str                 # cron expression
    recipient: EmailStr
    output_format: Literal["markdown", "html"] = "markdown"
    max_items: int = 15
    lookback_days: int = 7
    ranking_weights: dict[str, float] | None = None  # falls back to defaults

class Source(BaseModel):
    domain: str
    authority: float              # 0.0–1.0
    primary_content: Literal["paper", "repo", "post", "release", "video"]
    fetch_method: Literal["api", "rss", "scrape"]
    fetch_endpoint: str | None
    vetted_at: datetime
    valid_until: datetime         # vetted_at + 24h

class ResearchItem(BaseModel):
    item_id: UUID
    topic_slug: str
    url: HttpUrl
    canonical_url: str            # normalised, no query strings or fragments
    title: str
    summary: str                  # from source, not LLM-generated
    published_at: datetime | None
    fetched_at: datetime
    source_domain: str
    raw_content_excerpt: str      # first 4 KB of body for synthesiser
    engagement: dict[str, int]    # {stars: 1400, hn_points: 220} — whatever applies
    scores: dict[str, float]      # authority, engagement, recency, relevance, novelty
    composite_score: float
    synthesis: str | None         # populated only for top-N

class RunLog(BaseModel):
    run_id: UUID
    topic_slug: str
    started_at: datetime
    finished_at: datetime | None
    status: Literal["success", "partial", "failed"]
    items_considered: int
    items_shortlisted: int
    cost_pence: float
    llm_calls: dict               # {provider: {model: {input_tokens, output_tokens}}}
    error: str | None
```

### 3.2 SQLite schema

```sql
CREATE TABLE topics (
    slug TEXT PRIMARY KEY,
    last_success_at TIMESTAMP,
    last_failure_at TIMESTAMP,
    file_hash TEXT                -- detect topic-file changes
);

CREATE TABLE runs (
    run_id TEXT PRIMARY KEY,
    topic_slug TEXT NOT NULL,
    started_at TIMESTAMP NOT NULL,
    finished_at TIMESTAMP,
    status TEXT NOT NULL,
    cost_pence REAL NOT NULL DEFAULT 0,
    items_considered INTEGER,
    items_shortlisted INTEGER,
    error TEXT,
    log_path TEXT,
    FOREIGN KEY (topic_slug) REFERENCES topics(slug)
);

CREATE TABLE seen_items (
    topic_slug TEXT NOT NULL,
    canonical_url TEXT NOT NULL,
    title_hash TEXT NOT NULL,
    first_seen_at TIMESTAMP NOT NULL,
    last_score REAL,
    PRIMARY KEY (topic_slug, canonical_url)
);

CREATE TABLE sources_cache (
    topic_slug TEXT NOT NULL,
    domain TEXT NOT NULL,
    authority REAL NOT NULL,
    primary_content TEXT NOT NULL,
    fetch_method TEXT NOT NULL,
    fetch_endpoint TEXT,
    vetted_at TIMESTAMP NOT NULL,
    valid_until TIMESTAMP NOT NULL,
    PRIMARY KEY (topic_slug, domain)
);

CREATE TABLE cost_ledger (
    run_id TEXT PRIMARY KEY,
    date_local DATE NOT NULL,
    cost_pence REAL NOT NULL,
    provider TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES runs(run_id)
);

CREATE INDEX idx_cost_ledger_date ON cost_ledger(date_local);
CREATE INDEX idx_seen_items_topic ON seen_items(topic_slug);
```

### 3.3 Ranking formula (the "grounded" guarantee)

```
composite_score = Σ (weight_i × subscore_i)    for i in [authority, engagement, recency, relevance, novelty]

Each subscore_i ∈ [0, 100].
Default weights (sum to 1.0): authority=0.30, engagement=0.25, recency=0.20, relevance=0.20, novelty=0.05
```

| Sub-score | Source | How it's computed |
|-----------|--------|-------------------|
| **Authority** | `sources_cache.authority × 100` | Deterministic. LLM scored the source once; cached for 24h. |
| **Engagement** | Source-native signal, normalised | Deterministic. e.g. GitHub: `min(100, log(stars_in_period+1) × 20)`. arXiv: citation velocity. HN: log(upvotes). Per-source-type function in `scoring.py`. |
| **Recency** | Exponential decay from `published_at` | Deterministic. `100 × exp(-age_days / (lookback_days/2))` — full score at age 0, half at half-lookback. |
| **Relevance** | LLM judgment vs. brief + areas-of-interest | **The only LLM-judged sub-score.** Qwen 3.5 4B returns a JSON `{"relevance": 0-100, "rationale": "..."}`. Validated against schema; one retry on parse failure. |
| **Novelty** | Inverse cosine similarity vs. 30-day history | Deterministic. Compute sentence embedding (small local model, e.g. all-MiniLM-L6-v2 via `sentence-transformers`) of the title+summary; compare against the topic's last 30 days of seen items. `100 × (1 - max_cosine_similarity)`. |

The composite score is **reproducible** given identical inputs (only relevance varies on re-run because of LLM non-determinism — set `temperature=0` to minimise drift).

### 3.4 Cost model (explicit)

Assume 3 active topics, daily runs, ~120 items considered per run, top-15 synthesised.

| Step | LLM | Calls/run | Avg tokens/call | Cost/run (USD) | Cost/run (GBP) |
|------|-----|-----------|-----------------|---------------:|---------------:|
| Source vetting | Qwen 3.5 4B (local) | ~10 | 500 | £0.00 | £0.00 |
| Relevance scoring | Qwen 3.5 4B (local) | ~120 | 800 | £0.00 | £0.00 |
| Synthesis | Claude Haiku | 15 | ~1200 in / 300 out | ~$0.012 | ~£0.010 |

Daily total (3 topics): **~£0.03**. Monthly: **~£0.90** for LLM. Email is free. Total **well within the £5 cap**, with significant headroom for more topics or higher synthesis quality (Sonnet upgrade option).

Hard caps enforced in code:
- `MAX_SEARCH_QUERIES_PER_RUN = 8`
- `MAX_HAIKU_TOKENS_PER_RUN = 50000`
- `DAILY_COST_CEILING_PENCE = 50`

---

## Part 4 — Configuration and Secrets

### 4.1 Environment variables

All in `.env` (gitignored). `.env.example` is committed and documents the required surface. Startup validation via Pydantic Settings — fails fast with a clear message on any missing required value.

```bash
# .env.example — committed; documents the surface

# === LLM ===
ANTHROPIC_API_KEY=                            # required for synthesis
ANTHROPIC_MODEL=claude-haiku-4-5-20251001     # pinned model string
OLLAMA_HOST=http://localhost:11434
OLLAMA_MODEL=qwen3.5:4b-instruct-q4_K_M       # pinned model + quant

# === Email (Gmail SMTP + app password) ===
SMTP_HOST=smtp.gmail.com
SMTP_PORT=465
GMAIL_ADDRESS=arvind@gmail.com                # same address sends and receives
GMAIL_APP_PASSWORD=                           # 16-char app password (no spaces)

# === Optional source-side keys (improves rate limits) ===
GITHUB_TOKEN=                                 # raises GH API limit from 60/hr to 5000/hr
REDDIT_CLIENT_ID=
REDDIT_CLIENT_SECRET=

# === Cost guards ===
MAX_SEARCH_QUERIES_PER_RUN=8
MAX_HAIKU_TOKENS_PER_RUN=50000
DAILY_COST_CEILING_PENCE=50

# === Behaviour ===
TIMEZONE=Europe/London
LOG_LEVEL=INFO
```

### 4.2 Pre-commit hook (secrets protection)

Repo includes `.pre-commit-config.yaml` that runs `gitleaks` on every commit. Installed by `make setup` (or manual: `pre-commit install`). Blocks any commit that contains a recognised secret pattern.

### 4.3 Folder structure

```
/home/asoni/Downloads/Assignment/researchops-v2/
├── topics/                          # the only thing the user edits regularly
│   ├── ai-agents-trending.md
│   ├── arxiv-foundational.md
│   └── uk-public-sector-tech.md
├── src/researchops/
│   ├── __init__.py
│   ├── __main__.py                  # enables `python -m researchops`
│   ├── cli.py                       # Click-based CLI
│   ├── dispatcher.py                # cron entry point
│   ├── orchestrator.py              # the 8-step pipeline
│   ├── discovery.py                 # source discoverer
│   ├── fetchers/
│   │   ├── __init__.py
│   │   ├── base.py                  # Fetcher protocol
│   │   ├── arxiv.py
│   │   ├── github.py
│   │   ├── rss.py
│   │   ├── html.py
│   │   ├── hackernews.py
│   │   └── reddit.py
│   ├── scoring.py                   # ranking math + Ollama client
│   ├── synthesis.py                 # Claude Haiku client
│   ├── render.py                    # Jinja2 templates
│   ├── mailer.py                    # Gmail SMTP client
│   ├── memory.py                    # SQLite layer
│   ├── budget.py                    # cost + search budget enforcement
│   ├── config.py                    # env var validation (Pydantic Settings)
│   ├── models.py                    # Pydantic models
│   └── logging_config.py            # structured logging setup
├── templates/
│   ├── digest.md.j2
│   ├── digest.html.j2
│   └── failure.txt.j2
├── archive/                         # generated digests, git-tracked
├── runs/                            # JSON run logs, git-ignored
├── logs/                            # dispatcher stdout/stderr, git-ignored
├── backups/                         # nightly SQLite backups, git-ignored
├── tests/
│   ├── unit/
│   ├── contract/                    # fetcher contract tests with recorded responses
│   └── integration/                 # full pipeline with mocked LLMs
├── scripts/
│   ├── install-cron.sh              # adds the cron line idempotently
│   └── backup-db.sh                 # nightly SQLite backup
├── .env.example                     # committed; documents required env vars
├── .env                             # NEVER committed (.gitignore)
├── .gitignore
├── .pre-commit-config.yaml
├── pyproject.toml                   # uv project
├── Makefile                         # setup, test, lint, format, run
├── CLAUDE.md                        # build instructions for Claude Code
├── README.md
└── researchops.db                   # SQLite, git-ignored
```

---

## Part 5 — Test Strategy and Rollout

### 5.1 Test strategy

| Layer | What's tested | Tooling |
|-------|---------------|---------|
| **Unit** | Pure functions: ranking math, recency decay, canonical URL normalisation, dedup hash | pytest |
| **Contract** | Each fetcher returns valid `ResearchItem` from recorded API responses | pytest + `respx` for HTTP |
| **Integration** | Full pipeline on a fixture topic, mocked LLMs and SMTP | pytest |
| **End-to-end (dry)** | `researchops test-topic <slug>` against real APIs, no email sent | manual |
| **Smoke** | One real run per topic on Monday morning; failure emails the user | the system itself |

Coverage target: 80% line coverage on `src/researchops/`, with hard requirement of 100% on `scoring.py` and `budget.py` (the trust-critical modules).

### 5.2 Rollout plan

1. **Day 1** — Claude Code builds the repo from `CLAUDE.md`. Run `make setup`, install dependencies, install Ollama and pull `qwen3.5:4b-instruct-q4_K_M`, install cron line.
2. **Day 2** — Run two topics manually via `researchops test-topic` (AI agents + arXiv foundational). Tune ranking weights.
3. **Days 3–7** — Let the dispatcher run on cron. Validate cost telemetry, digest quality, and that the dispatcher catches new topic files within 5 minutes.
4. **Week 2** — Add the third (non-AI) topic to validate G1 (domain-agnostic).
5. **Week 3** — Review: does Qwen 3.5 4B's relevance scoring hold up? If not, upgrade to Qwen 3.5 8B (one-line `.env` change). Decide whether to archive v1.

### 5.3 What we'll learn by end of Week 2

- Whether autonomous source discovery finds high-authority sources in non-AI domains.
- Whether Qwen 3.5 4B is strong enough at relevance scoring on this hardware.
- Real monthly cost vs. £5 budget.
- Whether the three-tier digest layout matches how the user actually reads.

---

## Part 6 — Best-Practice Considerations Baked In

- **12-factor.** Config in env, stateless processes (dispatcher is invoked fresh every 5 min), logs to stdout, dev/prod parity (same code path locally and in tests).
- **SOLID.** Each fetcher is single-responsibility; Fetcher protocol enables Open/Closed for new sources; Scorer and Synthesiser depend on LLM-client *interfaces*, not concrete classes (so Ollama can be swapped for vLLM, or Haiku for Sonnet, without touching the pipeline).
- **Idempotency.** Re-running a topic for the same day yields the same digest content (subject to caches and LLM determinism). Seen-items table prevents duplicates.
- **Bounded autonomy.** Hard budgets (`MAX_SEARCH_QUERIES_PER_RUN`, `MAX_HAIKU_TOKENS_PER_RUN`, `DAILY_COST_CEILING_PENCE`) cap the agent's blast radius even on bad days.
- **Grounded output.** Synthesiser is constrained to source-provided context only. Templates render structured data; no LLM in the rendering path.
- **Observability.** Every run produces a structured JSON log. Cost and timing per step. Failures email a short notice with the log path.
- **Privacy.** Single-user system. No PII flows to third parties beyond the topic brief itself (which the user wrote). Synthesis content (which goes to Anthropic) is the LLM-readable excerpts of public-web items.
- **Recoverability.** Daily SQLite backup. Archive folder is in git and pushed nightly to a private GitHub backup.
- **Reproducibility.** Model strings and Ollama tags pinned in `.env.example`. Every run log records the exact model versions used.
