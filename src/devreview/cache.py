"""Disk-backed response cache for LLM completions keyed by (model_id, prompt, diff)."""

from __future__ import annotations

import hashlib
import inspect
import json
from pathlib import Path
from typing import Any

from devreview.llm import DEFAULT_MODEL, LLMResult
from devreview.reviewer import LLMClient

DEFAULT_CACHE_DIR = Path(".cache") / "devreview"


def make_cache_key(
    model_id: str,
    prompt: str,
    diff: str = "",
    system: str | None = None,
) -> str:
    """Return a deterministic SHA-256 hex digest for *(model_id, prompt, diff, system)*."""
    payload = json.dumps(
        {
            "model_id": model_id,
            "system": system or "",
            "prompt": prompt,
            "diff": diff,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ResponseCache:
    """Stores and retrieves raw LLM text responses on disk keyed by content hash."""

    def __init__(self, cache_dir: Path | str = DEFAULT_CACHE_DIR) -> None:
        self.cache_dir = Path(cache_dir)

    def _entry_path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def get(self, key: str) -> str | None:
        """Return cached response text for *key*, or ``None`` on a cache miss."""
        path = self._entry_path(key)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        text = data.get("text")
        return str(text) if isinstance(text, str) else None

    def set(
        self,
        key: str,
        text: str,
        *,
        model_id: str,
        input_tokens: int = 0,
        output_tokens: int = 0,
    ) -> Path:
        """Persist *text* under *key* atomically and return the cache file path."""
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path = self._entry_path(key)
        tmp_path = self.cache_dir / f"{key}.tmp"
        payload = {
            "key": key,
            "model_id": model_id,
            "text": text,
            "recorded_input_tokens": input_tokens,
            "recorded_output_tokens": output_tokens,
        }
        tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp_path.replace(path)
        return path


class CachedLLM:
    """Wraps an LLM client with record-and-replay disk caching.

    On a cache hit, returns identical response text with ``input_tokens=0`` and
    ``output_tokens=0`` so replayed calls cost nothing and never hit the network.
    """

    def __init__(
        self,
        inner: LLMClient,
        cache: ResponseCache,
        *,
        model: str = DEFAULT_MODEL,
        enabled: bool = True,
    ) -> None:
        self._inner = inner
        self._cache = cache
        self.model = model
        self.enabled = enabled
        self.current_diff: str = ""
        self.hits = 0
        self.misses = 0

        try:
            sig = inspect.signature(inner.complete)
            self._accepts_model = "model" in sig.parameters or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
            )
        except (ValueError, TypeError):
            self._accepts_model = False

    def complete(
        self,
        prompt: str,
        system: str | None = None,
        *,
        diff: str | None = None,
    ) -> Any:
        effective_diff = self.current_diff if diff is None else diff
        key = make_cache_key(
            model_id=self.model,
            prompt=prompt,
            diff=effective_diff,
            system=system,
        )

        if self.enabled:
            cached_text = self._cache.get(key)
            if cached_text is not None:
                self.hits += 1
                return LLMResult(text=cached_text, input_tokens=0, output_tokens=0)

        if self._accepts_model:
            res = self._inner.complete(prompt=prompt, system=system, model=self.model)  # type: ignore[call-arg]
        else:
            res = self._inner.complete(prompt=prompt, system=system)

        self.misses += 1
        if self.enabled:
            text = res.text if hasattr(res, "text") else str(res)
            in_toks = int(getattr(res, "input_tokens", 0))
            out_toks = int(getattr(res, "output_tokens", 0))
            self._cache.set(
                key,
                text,
                model_id=self.model,
                input_tokens=in_toks,
                output_tokens=out_toks,
            )
        return res
