# ResearchOps v2 — Product Requirements Document

**Author:** Arvind Soni
**Date:** 21 May 2026
**Status:** Final v1.0 — approved for build
**Supersedes:** ResearchOps v1 (CrewAI, hardcoded sources, GitHub Actions) — to be archived as `researchops-v1-archived`, not extended.
**Companion document:** `02_Design_ResearchOps_v2.md`
**Build instructions:** `CLAUDE.md` (project root)

---

## 1. Problem statement

> *"I constantly need to update my knowledge to keep it current. Manual browsing across multiple sources is time-consuming and an inefficient use of my time. I want a system that performs research on topics I define, ranks the information using grounded criteria, and emails me a digest on a schedule I control."*

The current state is fragmented: arXiv, GitHub Trending, HuggingFace, X/Twitter threads, vendor blogs, newsletters and Substacks all live in separate tabs. Browsing them takes 60–90 minutes a day and still misses high-signal items. v1 of ResearchOps reduced this for AI topics but locked the source list and the topic domain, so anything outside that lane (e.g. UK public sector tech, AWS releases, contracting market signals) goes uncovered.

## 2. Goals

| ID | Goal | Why it matters |
|----|------|----------------|
| G1 | Accept **any** research topic with a free-text brief and area of interest — not just AI. | v1's biggest limitation. v2 must be domain-agnostic. |
| G2 | Autonomously discover **authoritative sources** per topic at runtime. | Reduces the "we only look where we already look" blind spot. |
| G3 | Rank every item using an explicit, **grounded** scoring rubric with verifiable links. | Trust. The user must be able to audit the ranking. |
| G4 | Deliver a **markdown-first** digest by email on a configurable schedule, HTML when richer layout helps. | Markdown drops into Obsidian; HTML for tables/charts. |
| G5 | Keep recurring cost **bounded and predictable** (target ≤ £5/month). | Explicit user constraint. |
| G6 | **Zero hardcoded credentials.** All secrets and tunables in env vars, validated at startup. | v1 security gap; non-negotiable. |
| G7 | Easy to add or retire a topic without touching code. | Topics will churn. Config is data, not code. |

## 3. Non-goals

- Not a web app. No UI beyond config files, terminal output, and the emailed digest.
- Not a chatbot. No conversational interface to query past digests.
- Not real-time. Scheduled batch only.
- Not multi-tenant. Single user. No accounts, no auth, no public API.
- Not a paywall scraper. Will not bypass paywalls or violate ToS.

## 4. Users

Single primary user: **Arvind** — senior delivery lead, AI engineer. Reads on mobile and desktop, archives to Obsidian, expects citations on every claim.

## 5. Scope

### 5.1 In scope

1. **Topic intake.** One markdown file per topic in `topics/` with YAML front-matter (slug, schedule, recipient, format, caps, weights) and a free-text body (brief, areas of interest, avoid rules).
2. **Autonomous source discovery.** For each run, use web search to identify candidate authoritative sources for the topic. An LLM-driven vetting step scores sources for authority before any deep crawl.
3. **Multi-source collection.** Once sources are vetted, fetch items via APIs where available, RSS where present, HTML scraping as last resort. Respect `robots.txt` and rate limits.
4. **Ranking and grounding.** Every item is scored on a five-factor rubric. All sub-scores are visible in the output. Four of the five sub-scores are deterministic (computed from raw signals); only relevance is LLM-judged.
5. **Synthesis.** Short editorial pass — "what changed / why it matters" — produced by Claude Haiku for the top-N items only, grounded strictly in the item's own content.
6. **Delivery.** Render digest as markdown by default, HTML when topic requests it; send via Gmail SMTP with app password; archive a copy under `archive/YYYY-MM-DD/<topic-slug>.md`.
7. **Memory.** SQLite local file (`researchops.db`). Track seen items per topic so subsequent runs can flag novelty and skip duplicates.
8. **Observability.** Structured JSON run log per run. Failures email a short error notice.
9. **Scheduling.** A single Python dispatcher invoked every 5 minutes by local cron. The dispatcher reads all topic files, decides which are due (cron expression vs. last-run timestamp), and runs each due topic.

### 5.2 Out of scope (this release)

- Web UI / dashboard
- Slack, Telegram, WhatsApp delivery
- Multi-language digests
- PDF generation
- Public RSS endpoint for the archive
- GitHub Actions / cloud scheduler (local cron only — confirmed)
- Self-hosted runner setup
- Multimodal inputs (audio, video, image)

## 6. Two worked examples (from the original brief)

**Example 1 — Trending GitHub repos for AI agents.**
Topic file specifies brief = "track AI agent frameworks and runtimes", areas = "multi-agent orchestration, agent observability, MCP integrations". Expected output: ranked list of repos trending in the last 7 days, with star velocity, contributor diversity, README summary, and a paragraph explaining *why* the dev community is paying attention (cross-referenced with HN, Reddit, X threads from known voices).

**Example 2 — Foundational arXiv papers gaining traction.**
Topic file specifies brief = "find arXiv papers with potential to reset fundamentals, in the spirit of Attention Is All You Need". Expected output: papers from the last 30 days ranked by a *foundational-potential* signal — citation velocity, mentions by senior researchers on X, inclusion in Hugging Face Daily Papers, conference acceptance signal, and whether reference implementations have appeared on GitHub.

## 7. Constraints (user-stated)

| C | Constraint | Implication |
|----|-----------|-------------|
| C1 | **Cost ≤ £5/month** all-in (LLM + email + infra). | Local Qwen 3.5 4B (Ollama) for triage and scoring; Claude Haiku only for synthesis of top-N items. Hard per-run and per-day cost ceilings. |
| C2 | **Local infrastructure only.** Cron + Ollama on ZBook. No cloud schedulers. | Runs only when the laptop is on. This is acceptable — the user prefers reliability of "I see it when I open my machine" over background cloud runs. |
| C3 | **No new SaaS accounts.** | Email goes via Gmail SMTP + app password on the user's existing Google account. No Resend/Brevo. |
| C4 | **No hardcoded credentials.** Everything sensitive in env vars. | `.env` (gitignored) + `.env.example` (committed). Startup validation via Pydantic Settings. Pre-commit hook blocks secret commits. |
| C5 | **Best-practice architecture.** PRD + design before code; SOLID; 12-factor; testable. | Architecture documented in the Design doc; conventions enforced via `CLAUDE.md`. |
| C6 | **Markdown-first output.** | All templates authored as markdown. HTML rendered from markdown only when a topic requests it. |
| C7 | **Built by Claude Code in a single pass.** | `CLAUDE.md` is precise enough that a single Claude Code session can produce the working repo. |

## 8. Confirmed technology decisions (decision log)

| # | Question | Choice | Why |
|---|----------|--------|-----|
| 1 | LLM strategy | Local **Qwen 3.5 4B** (Ollama) for source vetting and item scoring; **Claude Haiku** for synthesis of top-N items only | Best 4B-class text model for English reasoning at the ZBook's CPU-only budget; Haiku keeps synthesis quality high at minimal cost |
| 2 | Source discovery | Fully autonomous — web-search per run, LLM-vetted, cached 24h | Solves v1's blind-spot problem; cost bounded by `MAX_SEARCH_QUERIES_PER_RUN` |
| 3 | Scheduler | **Local cron** running a Python dispatcher every 5 minutes | Truly £0; user-confirmed preference for local-only |
| 4 | Email delivery | **Gmail SMTP + app password**, same account for send and receive | No new SaaS account; deliverability to self is reliable |
| 5 | Topic configuration | Markdown files in `topics/` folder | Editor-friendly, trivial add/remove |
| 6 | Repository | Fresh `researchops-v2`; archive v1 as `researchops-v1-archived` | Clean cut, easier to reason about |
| 7 | Build tool | Claude Code reading `CLAUDE.md` | User's existing workflow |
| 8 | Local model | **Qwen 3.5 4B Instruct (Q4)** via Ollama | ~3 GB footprint, 4-bit quantised; smaller KV cache than Gemma 4 E4B; better English text reasoning at the 4B tier per April 2026 benchmarks |
| 9 | Project location | `/home/asoni/Downloads/Assignment/researchops-v2` | Matches user's existing folder convention |

## 9. Success metrics

| Metric | Target |
|--------|--------|
| Time saved per week vs. manual browsing | ≥ 4 hours |
| Digest read rate (user opens it) | ≥ 5 of 7 days for daily topics |
| "Useful item" rate | ≥ 60% of digest items worth clicking |
| Monthly cost | ≤ £5 all-in |
| Failed runs | ≤ 1 in 20 (excluding upstream source outages) |
| Time from config-add to first digest | ≤ 10 minutes (drop a markdown file, dispatcher picks it up) |

## 10. Risks and mitigations

| Risk | Likelihood | Impact | Mitigation |
|------|------------|--------|------------|
| Autonomous source discovery surfaces low-quality / SEO-spam sources | Med | High | LLM authority check before crawl; per-domain reputation list; blocklist of known content-farm domains |
| Cost overrun from too many web searches | Med | Med | Hard caps: `MAX_SEARCH_QUERIES_PER_RUN`, `MAX_HAIKU_TOKENS_PER_RUN`, `DAILY_COST_CEILING_PENCE`; dispatcher refuses to start a run that would breach the daily ceiling |
| Email lands in Gmail spam | Low | High | Sending Gmail → same Gmail is highest-trust path; multipart text+HTML; consistent From; sane Subject |
| Source-site rate limits (GitHub, arXiv) | Med | Low | Use authenticated GitHub token (raises limit from 60/hr to 5000/hr); exponential backoff; per-source request caps |
| Ollama model behaviour drifts on update | Low | Med | Pin model tag with explicit version in `.env`; record model + tag in every run log |
| Laptop off → digest doesn't arrive that day | High by design | Low | Documented and accepted: dispatcher catches up next run; "stale topic" warning if no successful run in 3× expected interval |
| Local SQLite corruption | Low | High | Daily backup of `researchops.db` to `backups/`; archive folder is a separate git repo, pushed nightly |
| Accidental secret commit | Low | High | `.gitignore` covers `.env` + `researchops.db` + `runs/`; pre-commit hook runs `gitleaks` |

## 11. Acceptance criteria

- [ ] Three topic files drive three different digests with no code changes.
- [ ] One of the topics is non-AI (e.g. UK contracting market) and produces a useful ranked digest — proves G1 domain-agnostic.
- [ ] No secret in any committed file. `.env.example` is the surface; `.env` is gitignored; `gitleaks` pre-commit hook installed.
- [ ] First-time setup completes in under 30 minutes following the README on a fresh Fedora install.
- [ ] Every item in a digest links to a URL that resolves and matches the summary.
- [ ] Monthly cost over 30 days with ≥ 3 topics running is ≤ £5.
- [ ] Cron dispatcher detects new topic files within 5 minutes of being dropped in `topics/`.
- [ ] `researchops test-topic <slug>` runs end-to-end without sending email — for safe iteration.

## 12. Deferred to the Design document

- Component breakdown and data flow
- Exact data model (`Topic`, `Source`, `ResearchItem`, `RunLog`)
- Ranking formula and weight defaults
- Cron + dispatcher mechanics
- Error handling, retry, and idempotency strategy
- Test strategy and rollout plan
