"""LLM client wrapper with retry/backoff and test fake."""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass

from groq import Groq, RateLimitError

DEFAULT_MODEL = "openai/gpt-oss-20b"
_LOCK = threading.Lock()


@dataclass(frozen=True)
class LLMResult:
    """Standardized result returned by LLM completion."""

    text: str
    input_tokens: int
    output_tokens: int


class FakeLLM:
    """Scripted fake LLM for fast, cost-free, deterministic tests."""

    def __init__(self, responses: list[str] | None = None) -> None:
        self.responses = list(responses or [])
        self.history: list[dict[str, str | None]] = []

    def complete(
        self,
        prompt: str,
        system: str | None = None,
        model: str | None = None,
        max_retries: int = 3,
    ) -> LLMResult:
        if not self.responses:
            raise IndexError("No more scripted responses available in FakeLLM")
        reply = self.responses.pop(0)
        self.history.append({"prompt": prompt, "system": system, "model": model})

        # Estimate tokens roughly (1 token ~ 4 chars, minimum 1)
        in_toks = max(1, len(prompt) // 4 + (len(system or "") // 4))
        out_toks = max(1, len(reply) // 4)
        return LLMResult(text=reply, input_tokens=in_toks, output_tokens=out_toks)


def _get_api_key() -> str:
    key = os.getenv("GROQ_API_KEY") or os.getenv("LLM_API_KEY")
    if not key:
        raise RuntimeError(
            "GROQ_API_KEY environment variable is not set. Please set GROQ_API_KEY in your environment or .env file."
        )
    return key


def complete(
    prompt: str,
    system: str | None = None,
    model: str | None = None,
    max_retries: int = 3,
) -> LLMResult:
    """Send a completion prompt to the Groq LLM API.

    Handles 429 rate limits with exponential backoff up to max_retries.
    Serializes requests via a lock to avoid parallel hits on free-tier limits.
    """
    api_key = _get_api_key()
    selected_model = model or DEFAULT_MODEL

    messages: list[dict[str, str]] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    client = Groq(api_key=api_key)

    with _LOCK:
        delay = 2.0
        for attempt in range(max_retries + 1):
            try:
                response = client.chat.completions.create(
                    model=selected_model,
                    messages=messages,  # type: ignore[arg-type]
                )
                text = response.choices[0].message.content or ""
                input_tokens = response.usage.prompt_tokens if response.usage else 0
                output_tokens = response.usage.completion_tokens if response.usage else 0
                return LLMResult(
                    text=text,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                )
            except RateLimitError:
                if attempt >= max_retries:
                    raise
                time.sleep(delay)
                delay *= 2.0

    raise RuntimeError("Unexpected completion failure without exception")
