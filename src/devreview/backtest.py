"""End-to-end backtest runner with mandatory cost and token spending caps."""

from __future__ import annotations

import inspect
import random
import sys
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO

from devreview import llm as live_llm
from devreview.cache import DEFAULT_CACHE_DIR, CachedLLM, ResponseCache
from devreview.dataset.builder import Case, read_dataset
from devreview.llm import DEFAULT_MODEL
from devreview.metrics import (
    DEFAULT_MODELS_PATH,
    Metrics,
    compute_cost_usd,
    compute_metrics,
    format_metrics_summary,
    save_run,
)
from devreview.reviewer import (
    REVIEWER_SYSTEM_PROMPT,
    REVIEWER_USER_PROMPT_TEMPLATE,
    Finding,
    LLMClient,
    ParsingError,
    review_diff,
)
from devreview.scorer import CaseResult, score_case

_ESTIMATED_OUTPUT_TOKENS_PER_CASE = 150


@dataclass(frozen=True)
class BacktestSummary:
    """Summary returned at the end of a backtest run."""

    run_path: Path | None
    metrics: Metrics
    stopped_reason: str | None
    cases_evaluated: int
    cases_planned: int
    parse_errors: int
    results: list[CaseResult]
    findings_by_case: dict[str, list[Finding]]
    cache_hits: int = 0
    cache_misses: int = 0


class _TrackingLLM:
    """Wraps an LLM client to pin a model and accumulate token usage."""

    def __init__(self, inner: LLMClient, model: str | None = None) -> None:
        self._inner = inner
        self._model = model
        self.input_tokens = 0
        self.output_tokens = 0
        try:
            sig = inspect.signature(inner.complete)
            self._accepts_model = "model" in sig.parameters or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
            )
        except (ValueError, TypeError):
            self._accepts_model = False

    def complete(self, prompt: str, system: str | None = None) -> Any:
        if self._model is not None and self._accepts_model:
            res = self._inner.complete(prompt=prompt, system=system, model=self._model)  # type: ignore[call-arg]
        else:
            res = self._inner.complete(prompt=prompt, system=system)
        self.input_tokens += int(getattr(res, "input_tokens", 0))
        self.output_tokens += int(getattr(res, "output_tokens", 0))
        return res


def load_cases(
    dataset_path: Path | str,
    limit: int | None = None,
    seed: int | None = None,
) -> list[Case]:
    """Load cases from *dataset_path*, optionally capped at *limit* cases.

    When *seed* is provided alongside *limit*, draws a deterministic balanced sample
    across ``buggy`` and ``clean`` labels and shuffles them so partial runs cover both.
    """
    cases = read_dataset(str(dataset_path))
    if limit is None or limit >= len(cases):
        return cases
    if limit <= 0:
        return []

    if seed is None:
        return cases[:limit]

    rng = random.Random(seed)  # nosec: B311  # deterministic evaluation sampling, not security
    buggy = [c for c in cases if c.label == "buggy"]
    clean = [c for c in cases if c.label == "clean"]
    rng.shuffle(buggy)
    rng.shuffle(clean)

    target_buggy = min(len(buggy), limit // 2)
    target_clean = min(len(clean), limit - target_buggy)
    # Top up from whichever bucket still has cases if one bucket was short
    shortfall = limit - (target_buggy + target_clean)
    if shortfall > 0:
        extra_buggy = min(len(buggy) - target_buggy, shortfall)
        target_buggy += extra_buggy
        shortfall -= extra_buggy
    if shortfall > 0:
        target_clean += min(len(clean) - target_clean, shortfall)

    selected = buggy[:target_buggy] + clean[:target_clean]
    rng.shuffle(selected)
    return selected


def estimate_backtest(
    cases: list[Case],
    model: str,
    models_path: Path | str = DEFAULT_MODELS_PATH,
) -> dict[str, Any]:
    """Estimate input/output tokens and USD spend before running any LLM calls."""
    est_in = 0
    for c in cases:
        prompt_text = REVIEWER_USER_PROMPT_TEMPLATE.format(diff=c.diff)
        est_in += max(1, (len(REVIEWER_SYSTEM_PROMPT) + len(prompt_text)) // 4)
    est_out = len(cases) * _ESTIMATED_OUTPUT_TOKENS_PER_CASE
    est_cost = compute_cost_usd(model, est_in, est_out, models_path=models_path)
    buggy_count = sum(1 for c in cases if c.label == "buggy")
    clean_count = len(cases) - buggy_count
    return {
        "total_cases": len(cases),
        "buggy_cases": buggy_count,
        "clean_cases": clean_count,
        "estimated_input_tokens": est_in,
        "estimated_output_tokens": est_out,
        "estimated_total_tokens": est_in + est_out,
        "estimated_cost_usd": est_cost,
    }


def _check_caps(
    total_tokens: int,
    total_cost_usd: float,
    max_tokens: int,
    max_cost_usd: float,
) -> str | None:
    """Return a stop message if either spending cap has been reached, else None."""
    if total_tokens >= max_tokens:
        return f"Stopped cleanly: max_tokens cap reached ({total_tokens} >= {max_tokens})"
    if total_cost_usd >= max_cost_usd:
        return f"Stopped cleanly: max_cost_usd cap reached (${total_cost_usd:.6f} >= ${max_cost_usd:.6f})"
    return None


def run_backtest(
    dataset_path: Path | str,
    *,
    max_cost_usd: float,
    max_tokens: int,
    limit: int | None = None,
    seed: int | None = None,
    model: str = DEFAULT_MODEL,
    tolerance: int = 3,
    runs_dir: Path | str = Path("runs"),
    models_path: Path | str = DEFAULT_MODELS_PATH,
    llm_client: LLMClient | None = None,
    use_cache: bool = True,
    cache_dir: Path | str = DEFAULT_CACHE_DIR,
    estimate_only: bool = False,
    delay_seconds: float = 0.0,
    extra_config: Mapping[str, Any] | None = None,
    output: TextIO | None = None,
) -> BacktestSummary:
    """Run an end-to-end backtest against *dataset_path* enforcing cost and token caps."""
    if max_cost_usd < 0:
        raise ValueError(f"max_cost_usd must be non-negative, got {max_cost_usd}")
    if max_tokens < 0:
        raise ValueError(f"max_tokens must be non-negative, got {max_tokens}")
    if tolerance < 0:
        raise ValueError(f"tolerance must be non-negative, got {tolerance}")
    if delay_seconds < 0:
        raise ValueError(f"delay_seconds must be non-negative, got {delay_seconds}")

    out = output or sys.stdout
    cases = load_cases(dataset_path, limit=limit, seed=seed)
    est = estimate_backtest(cases, model=model, models_path=models_path)

    print("Backtest estimate:", file=out)
    print(
        f"  Dataset: {dataset_path} ({est['total_cases']} cases: "
        f"{est['buggy_cases']} buggy, {est['clean_cases']} clean)",
        file=out,
    )
    print(f"  Model: {model}", file=out)
    print(
        f"  Estimated tokens: ~{est['estimated_input_tokens']} in + ~{est['estimated_output_tokens']} out "
        f"= ~{est['estimated_total_tokens']} total",
        file=out,
    )
    print(f"  Estimated cost: ~${est['estimated_cost_usd']:.4f} USD", file=out)
    print(f"  Caps: max_cost_usd=${max_cost_usd:.4f}, max_tokens={max_tokens}", file=out)

    if estimate_only:
        empty_metrics = compute_metrics([])
        print("Estimate-only mode: no LLM calls executed.", file=out)
        return BacktestSummary(
            run_path=None,
            metrics=empty_metrics,
            stopped_reason="estimate_only",
            cases_evaluated=0,
            cases_planned=len(cases),
            parse_errors=0,
            results=[],
            findings_by_case={},
        )

    client: LLMClient = llm_client if llm_client is not None else live_llm
    cached_client = CachedLLM(
        client,
        ResponseCache(cache_dir),
        model=model,
        enabled=use_cache,
    )
    tracker = _TrackingLLM(cached_client, model=model)

    results: list[CaseResult] = []
    findings_by_case: dict[str, list[Finding]] = {}
    parse_errors = 0
    stopped_reason: str | None = None
    last_case_called_api = False

    for idx, case in enumerate(cases):
        current_tokens = tracker.input_tokens + tracker.output_tokens
        current_cost = compute_cost_usd(model, tracker.input_tokens, tracker.output_tokens, models_path=models_path)
        stopped_reason = _check_caps(current_tokens, current_cost, max_tokens, max_cost_usd)
        if stopped_reason is not None:
            print(stopped_reason, file=out)
            break

        if last_case_called_api and delay_seconds > 0:
            time.sleep(delay_seconds)

        prev_misses = cached_client.misses
        cached_client.current_diff = case.diff
        try:
            findings = review_diff(case.diff, tracker)
        except ParsingError as exc:
            parse_errors += 1
            findings = []
            print(f"Warning: case {case.id} failed JSON parsing ({exc}); recorded 0 findings.", file=out)
        last_case_called_api = cached_client.misses > prev_misses

        findings_by_case[case.id] = findings
        results.append(score_case(case, findings, tolerance=tolerance))

        updated_tokens = tracker.input_tokens + tracker.output_tokens
        updated_cost = compute_cost_usd(model, tracker.input_tokens, tracker.output_tokens, models_path=models_path)
        cap_msg = _check_caps(updated_tokens, updated_cost, max_tokens, max_cost_usd)
        if cap_msg is not None and idx < len(cases) - 1:
            stopped_reason = cap_msg
            print(stopped_reason, file=out)
            break
        if cap_msg is not None and idx == len(cases) - 1:
            # Cap was hit on the final case; still record clearly
            stopped_reason = cap_msg
            print(stopped_reason, file=out)

    total_cost = compute_cost_usd(model, tracker.input_tokens, tracker.output_tokens, models_path=models_path)
    metrics = compute_metrics(
        results,
        total_input_tokens=tracker.input_tokens,
        total_output_tokens=tracker.output_tokens,
        total_cost_usd=total_cost,
    )

    config: dict[str, Any] = {
        "dataset": str(dataset_path),
        "limit": limit,
        "seed": seed,
        "tolerance": tolerance,
        "max_cost_usd": max_cost_usd,
        "max_tokens": max_tokens,
        "use_cache": use_cache,
        "cache_hits": cached_client.hits,
        "cache_misses": cached_client.misses,
        "parse_errors": parse_errors,
        "stopped_reason": stopped_reason,
    }
    if extra_config:
        config.update(extra_config)

    run_path = save_run(
        model=model,
        config=config,
        results=results,
        input_tokens=tracker.input_tokens,
        output_tokens=tracker.output_tokens,
        runs_dir=runs_dir,
        models_path=models_path,
        metrics=metrics,
    )

    print("", file=out)
    print(format_metrics_summary(metrics), file=out)
    if use_cache:
        print(f"Cache:             {cached_client.hits} hits / {cached_client.misses} misses", file=out)
    else:
        print("Cache:             disabled (--no-cache)", file=out)
    print(f"Saved run to: {run_path}", file=out)

    return BacktestSummary(
        run_path=run_path,
        metrics=metrics,
        stopped_reason=stopped_reason,
        cases_evaluated=len(results),
        cases_planned=len(cases),
        parse_errors=parse_errors,
        results=results,
        findings_by_case=findings_by_case,
        cache_hits=cached_client.hits,
        cache_misses=cached_client.misses,
    )
