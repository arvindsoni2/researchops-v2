---
slug: ai-agents-trending
title: AI Agents — Trending Repos & Foundational Papers
schedule: "0 7 * * 1,3,5"
recipient: soni.arvind@gmail.com
output_format: markdown
max_items: 15
lookback_days: 7
ranking_weights:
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
- Agent-to-agent protocols (A2A, OpenAI Agents SDK, Anthropic tool use patterns)

# Avoid

- Influencer threads with no underlying artefact
- Toy/portfolio repos under 100 stars unless from a known author
- Repackaged tutorial content
- Pure RLHF or pre-training papers with no agent application
