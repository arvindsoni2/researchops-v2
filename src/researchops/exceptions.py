from __future__ import annotations


class ResearchOpsError(Exception):
    """Base class for all ResearchOps errors."""


class BudgetExceeded(ResearchOpsError):
    """Raised when a cost or query cap would be breached."""


class FetcherError(ResearchOpsError):
    """Raised when a fetcher fails to retrieve items."""


class LLMError(ResearchOpsError):
    """Raised when an LLM call fails or returns unparseable output."""


class ConfigError(ResearchOpsError):
    """Raised when required configuration is missing or invalid."""
