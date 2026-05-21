from __future__ import annotations

from typing import Any

import anthropic

from ..exceptions import LLMError
from ..logging_config import get_logger

logger = get_logger(__name__)

# Haiku pricing as of May 2026 — update this constant when pricing changes.
# claude-haiku-4-5: input $0.80/MTok, output $4.00/MTok
_HAIKU_INPUT_COST_PER_TOKEN_PENCE = 0.80 / 1_000_000 * 100 * 1.28  # USD→GBP at ~0.78
_HAIKU_OUTPUT_COST_PER_TOKEN_PENCE = 4.00 / 1_000_000 * 100 * 1.28


class AnthropicClient:
    """LLMClient implementation backed by the Anthropic API (Claude Haiku).

    Records token usage and cost via memory.add_cost() after every call.
    Only synthesis goes through here — never call this from scoring or vetting.
    """

    def __init__(self, api_key: str, model: str, run_id: str, memory: Any) -> None:
        self._client = anthropic.Anthropic(api_key=api_key)
        self._model = model
        self._run_id = run_id
        self._memory = memory
        self._total_input_tokens = 0
        self._total_output_tokens = 0

    def complete(
        self,
        prompt: str,
        schema: dict[str, Any] | None = None,
    ) -> dict[str, Any] | str:
        # schema is ignored for Haiku — synthesis always returns plain text
        try:
            msg = self._client.messages.create(
                model=self._model,
                max_tokens=1024,
                messages=[{"role": "user", "content": prompt}],
            )
        except anthropic.APIError as exc:
            raise LLMError(f"Anthropic API error: {exc}") from exc

        in_tok = msg.usage.input_tokens
        out_tok = msg.usage.output_tokens
        self._total_input_tokens += in_tok
        self._total_output_tokens += out_tok

        cost_pence = (
            in_tok * _HAIKU_INPUT_COST_PER_TOKEN_PENCE
            + out_tok * _HAIKU_OUTPUT_COST_PER_TOKEN_PENCE
        )
        self._memory.add_cost(self._run_id, cost_pence, "anthropic")
        logger.debug(
            "Haiku call: in=%d out=%d cost=%.4fp", in_tok, out_tok, cost_pence
        )

        content = msg.content[0]
        if hasattr(content, "text"):
            return str(content.text)
        return str(content)

    @property
    def total_tokens(self) -> dict[str, int]:
        return {
            "input_tokens": self._total_input_tokens,
            "output_tokens": self._total_output_tokens,
        }
