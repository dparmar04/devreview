"""Metrics aggregation, cost calculation from config/models.json, and run persistence."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from devreview.scorer import CaseResult

DEFAULT_MODELS_PATH = Path(__file__).resolve().parents[2] / "config" / "models.json"


@dataclass(frozen=True)
class Metrics:
    """Aggregated counts, rates, token totals, and spend for an evaluation run."""

    total_cases: int
    buggy_cases: int
    caught_buggy_cases: int
    clean_cases: int
    flagged_clean_cases: int
    matched_findings: int
    total_findings: int
    recall: float
    false_alarm_rate: float
    finding_precision: float
    cost_per_bug_caught: float | None
    total_input_tokens: int
    total_output_tokens: int
    total_cost_usd: float


def load_model_catalog(models_path: Path | str = DEFAULT_MODELS_PATH) -> dict[str, dict[str, Any]]:
    """Load model pricing definitions from *models_path* keyed by ``model_id``."""
    path = Path(models_path)
    entries = json.loads(path.read_text(encoding="utf-8"))
    return {str(entry["model_id"]): entry for entry in entries}


def compute_cost_usd(
    model_id: str,
    input_tokens: int,
    output_tokens: int,
    models_path: Path | str = DEFAULT_MODELS_PATH,
) -> float:
    """Compute USD spend from token counts using rates in ``config/models.json``."""
    if input_tokens < 0 or output_tokens < 0:
        raise ValueError(f"Token counts must be non-negative, got input={input_tokens}, output={output_tokens}")

    catalog = load_model_catalog(models_path)
    if model_id not in catalog:
        raise ValueError(f"Unknown model_id {model_id!r} in {models_path}")

    spec = catalog[model_id]
    in_price = float(spec["input_price_per_mtok"])
    out_price = float(spec["output_price_per_mtok"])
    return (input_tokens / 1_000_000) * in_price + (output_tokens / 1_000_000) * out_price


def compute_metrics(
    results: Sequence[CaseResult],
    total_input_tokens: int = 0,
    total_output_tokens: int = 0,
    total_cost_usd: float = 0.0,
) -> Metrics:
    """Compute fixed Phase 2 evaluation metrics from per-case ``CaseResult`` items."""
    buggy_results = [r for r in results if r.label == "buggy"]
    clean_results = [r for r in results if r.label == "clean"]

    buggy_cases = len(buggy_results)
    caught_buggy_cases = sum(1 for r in buggy_results if r.caught)
    clean_cases = len(clean_results)
    flagged_clean_cases = sum(1 for r in clean_results if r.false_alarm)
    matched_findings = sum(r.matched_findings for r in results)
    total_findings = sum(r.total_findings for r in results)

    recall = caught_buggy_cases / buggy_cases if buggy_cases > 0 else 0.0
    false_alarm_rate = flagged_clean_cases / clean_cases if clean_cases > 0 else 0.0
    finding_precision = matched_findings / total_findings if total_findings > 0 else 0.0
    cost_per_bug_caught = total_cost_usd / caught_buggy_cases if caught_buggy_cases > 0 else None

    return Metrics(
        total_cases=len(results),
        buggy_cases=buggy_cases,
        caught_buggy_cases=caught_buggy_cases,
        clean_cases=clean_cases,
        flagged_clean_cases=flagged_clean_cases,
        matched_findings=matched_findings,
        total_findings=total_findings,
        recall=recall,
        false_alarm_rate=false_alarm_rate,
        finding_precision=finding_precision,
        cost_per_bug_caught=cost_per_bug_caught,
        total_input_tokens=total_input_tokens,
        total_output_tokens=total_output_tokens,
        total_cost_usd=total_cost_usd,
    )


def format_metrics_summary(metrics: Metrics) -> str:
    """Format metrics as plain text, printing raw counts next to every percentage."""
    cost_str = (
        f"${metrics.cost_per_bug_caught:.4f} (${metrics.total_cost_usd:.4f} / {metrics.caught_buggy_cases})"
        if metrics.cost_per_bug_caught is not None
        else f"N/A (${metrics.total_cost_usd:.4f} / 0)"
    )
    lines = [
        f"Recall:            {metrics.recall * 100:.1f}% ({metrics.caught_buggy_cases}/{metrics.buggy_cases})",
        f"False-alarm rate:  {metrics.false_alarm_rate * 100:.1f}% ({metrics.flagged_clean_cases}/{metrics.clean_cases})",
        f"Finding precision: {metrics.finding_precision * 100:.1f}% ({metrics.matched_findings}/{metrics.total_findings})",
        f"Cost per bug caught: {cost_str}",
        f"Tokens:            {metrics.total_input_tokens} in / {metrics.total_output_tokens} out",
    ]
    return "\n".join(lines)


def save_run(
    *,
    model: str,
    config: Mapping[str, Any],
    results: Sequence[CaseResult],
    input_tokens: int,
    output_tokens: int,
    runs_dir: Path | str = Path("runs"),
    models_path: Path | str = DEFAULT_MODELS_PATH,
    timestamp: str | None = None,
    metrics: Metrics | None = None,
) -> Path:
    """Save a complete run record to ``runs/<timestamp>.json`` and return its path."""
    total_cost_usd = compute_cost_usd(model, input_tokens, output_tokens, models_path=models_path)
    computed = metrics or compute_metrics(
        results,
        total_input_tokens=input_tokens,
        total_output_tokens=output_tokens,
        total_cost_usd=total_cost_usd,
    )

    stamp = timestamp or datetime.now(UTC).strftime("%Y-%m-%dT%H-%M-%S-%fZ")
    target_dir = Path(runs_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    out_path = target_dir / f"{stamp}.json"

    payload = {
        "timestamp": stamp,
        "model": model,
        "config": dict(config),
        "counts": {
            "total_cases": computed.total_cases,
            "buggy_cases": computed.buggy_cases,
            "caught_buggy_cases": computed.caught_buggy_cases,
            "clean_cases": computed.clean_cases,
            "flagged_clean_cases": computed.flagged_clean_cases,
            "matched_findings": computed.matched_findings,
            "total_findings": computed.total_findings,
        },
        "metrics": {
            "recall": computed.recall,
            "false_alarm_rate": computed.false_alarm_rate,
            "finding_precision": computed.finding_precision,
            "cost_per_bug_caught": computed.cost_per_bug_caught,
        },
        "tokens": {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
            "total_cost_usd": total_cost_usd,
        },
        "results": [asdict(r) for r in results],
    }

    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return out_path
