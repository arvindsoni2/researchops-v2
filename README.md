# ResearchOps v2

Autonomous research digest: define a topic, get a ranked email digest on a schedule you control.

## What it is

A local Python daemon that runs on cron (every 5 minutes), checks which topics are due, fetches from authoritative sources (arXiv, GitHub, HN, Reddit, RSS), ranks every item on a five-factor rubric, synthesises "why it matters" via Claude Haiku, and emails a three-tier digest. Zero cloud infrastructure. Everything runs on your laptop.

## Install

**Requirements:** Python 3.12+, `uv`, Ollama installed, Gmail account.

```bash
cd /home/asoni/Downloads/Assignment/researchops-v2
make setup
```

## Set env vars

```bash
cp .env.example .env
# Edit .env — fill in:
#   ANTHROPIC_API_KEY   — from console.anthropic.com
#   GMAIL_ADDRESS       — your Gmail address
#   GMAIL_APP_PASSWORD  — 16-char app password from myaccount.google.com/apppasswords
#   GITHUB_TOKEN        — optional, raises API limit from 60 to 5000/hr
```

## Install Ollama and pull the model

```bash
# Install Ollama: https://ollama.ai/download
ollama pull qwen3.5:4b-instruct-q4_K_M
```

## Initialize the database

```bash
python -m researchops db-init
```

## Install the cron line

```bash
make install-cron
# Adds: */5 * * * * cd <project> && .venv/bin/python -m researchops.dispatcher >> logs/dispatcher.log 2>&1
```

## Where do I add a topic?

Drop a markdown file in `topics/`. The dispatcher picks it up on the next 5-minute tick.

```bash
cp topics/ai-agents-trending.md topics/my-new-topic.md
# Edit the YAML front-matter (slug, title, schedule, recipient) and brief body
```

**Pause a topic:** rename `topics/foo.md` → `topics/foo.md.paused`.
**Remove a topic:** delete the file. Archive is retained.

## CLI reference

```
python -m researchops list                     # topics with next-run time
python -m researchops test-topic <slug>        # dry-run: no email sent
python -m researchops run <slug>               # run one topic now
python -m researchops run --all                # run all due topics now
python -m researchops cost                     # last-30-day cost breakdown
python -m researchops budget                   # remaining budget today
python -m researchops db-init                  # initialise SQLite schema
python -m researchops db-backup                # backup researchops.db
```

## How to debug

1. Check `logs/dispatcher.log` for cron output.
2. Check `runs/<topic-slug>/<timestamp>.json` for the full run log.
3. Run `python -m researchops test-topic <slug>` — fetches and scores, no email.
4. Set `LOG_LEVEL=DEBUG` in `.env` for verbose output.

## Cost

~£0.03/day with 3 daily topics. Monthly ≤ £1 for LLM (Haiku synthesis). Ollama runs locally at £0.

Hard caps enforced: `MAX_HAIKU_TOKENS_PER_RUN`, `MAX_SEARCH_QUERIES_PER_RUN`, `DAILY_COST_CEILING_PENCE`.
