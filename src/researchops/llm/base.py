from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class LLMClient(Protocol):
    """Minimal interface for all LLM backends.

    pipeline code must only call this interface, never underlying SDKs directly.
    """

    def complete(
        self,
        prompt: str,
        schema: dict[str, Any] | None = None,
    ) -> dict[str, Any] | str:
        """Send a completion request.

        If schema is provided, the client returns a dict validated against it.
        Otherwise returns the raw text response as a str.
        """
        ...
