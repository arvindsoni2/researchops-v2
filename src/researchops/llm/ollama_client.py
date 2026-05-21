from __future__ import annotations

import json
from typing import Any

import ollama

from ..exceptions import LLMError
from ..logging_config import get_logger

logger = get_logger(__name__)


class OllamaClient:
    """LLMClient implementation backed by local Ollama.

    temperature=0 for deterministic scoring — only relevance goes through LLM,
    and we want minimal drift across re-runs.
    """

    def __init__(self, host: str, model: str) -> None:
        self._client = ollama.Client(host=host)
        self._model = model

    def complete(
        self,
        prompt: str,
        schema: dict[str, Any] | None = None,
    ) -> dict[str, Any] | str:
        if schema is not None:
            return self._complete_json(prompt, schema)
        return self._complete_text(prompt)

    def _complete_text(self, prompt: str) -> str:
        try:
            resp = self._client.generate(
                model=self._model,
                prompt=prompt,
                options={"temperature": 0},
            )
            return str(resp.response).strip()
        except Exception as exc:
            raise LLMError(f"Ollama text completion failed: {exc}") from exc

    def _complete_json(self, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        json_prompt = (
            f"{prompt}\n\nRespond with valid JSON only, matching this schema:\n"
            f"{json.dumps(schema, indent=2)}"
        )
        for attempt in range(2):
            try:
                resp = self._client.generate(
                    model=self._model,
                    prompt=json_prompt,
                    format="json",
                    options={"temperature": 0},
                )
                raw = str(resp.response).strip()
                parsed: dict[str, Any] = json.loads(raw)
                return parsed
            except json.JSONDecodeError as exc:
                if attempt == 0:
                    logger.warning("JSON parse failed on attempt 1, retrying with stricter prompt")
                    json_prompt = (
                        "Output ONLY valid JSON — no prose, no markdown fences, no explanation.\n"
                        + json_prompt
                    )
                else:
                    raise LLMError(f"Ollama JSON response unparseable after retry: {exc}") from exc
            except Exception as exc:
                raise LLMError(f"Ollama JSON completion failed: {exc}") from exc

        # unreachable, but satisfies mypy
        raise LLMError("Ollama JSON completion failed after all attempts")
