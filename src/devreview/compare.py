"""Compare two saved backtest runs on the exact same dataset (paired evaluation)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any


class DatasetMismatchError(ValueError):
    """Raised when attempting to compare runs built on different datasets or case sets."""


@dataclass(frozen=True)
class CompareReport:
    """Paired comparison between baseline ``run_a`` and candidate ``run_b``."""

    dataset: str
    run_a_path: str
    run_b_path: str
    recall_a: float
    recall_b: float
    recall_delta: float
    false_alarm_a: float
    false_alarm_b: float
    false_alarm_delta: float
    precision_a: float
    precision_b: float
    precision_delta: float
    cost_per_bug_a: float | None
    cost_per_bug_b: float | None
    cost_per_bug_delta: float | None
    counts_a: dict[str, int]
    counts_b: dict[str, int]
    caught_to_missed: list[str]
    missed_to_caught: list[str]
    quiet_to_flagged: list[str]
    flagged_to_quiet: list[str]


def _normalize_dataset_name(name: Any) -> str:
    if not isinstance(name, str) or not name.strip():
        return ""
    return PurePosixPath(name.strip().replace("\\", "/")).as_posix()


def _load_run(path: Path | str) -> dict[str, Any]:
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"Run file not found: {file_path}")
    return json.loads(file_path.read_text(encoding="utf-8"))


def compare_runs(run_a_path: Path | str, run_b_path: Path | str) -> CompareReport:
    """Compare *run_a_path* (baseline) vs *run_b_path* (candidate) on the same dataset."""
    run_a = _load_run(run_a_path)
    run_b = _load_run(run_b_path)

    ds_a = _normalize_dataset_name(run_a.get("config", {}).get("dataset"))
    ds_b = _normalize_dataset_name(run_b.get("config", {}).get("dataset"))
    if not ds_a or not ds_b or ds_a != ds_b:
        raise DatasetMismatchError(f"Cannot compare runs from different datasets: {ds_a!r} vs {ds_b!r}")

    a_by_id = {str(r["case_id"]): r for r in run_a.get("results", [])}
    b_by_id = {str(r["case_id"]): r for r in run_b.get("results", [])}
    if set(a_by_id.keys()) != set(b_by_id.keys()):
        raise DatasetMismatchError(
            f"Cannot compare runs that evaluated different sets of cases ({len(a_by_id)} vs {len(b_by_id)} cases)."
        )

    caught_to_missed: list[str] = []
    missed_to_caught: list[str] = []
    quiet_to_flagged: list[str] = []
    flagged_to_quiet: list[str] = []

    for cid in sorted(a_by_id.keys()):
        ra = a_by_id[cid]
        rb = b_by_id[cid]
        if ra.get("label") == "buggy":
            if ra.get("caught") and not rb.get("caught"):
                caught_to_missed.append(cid)
            elif not ra.get("caught") and rb.get("caught"):
                missed_to_caught.append(cid)
        elif ra.get("label") == "clean":
            if not ra.get("false_alarm") and rb.get("false_alarm"):
                quiet_to_flagged.append(cid)
            elif ra.get("false_alarm") and not rb.get("false_alarm"):
                flagged_to_quiet.append(cid)

    metrics_a = run_a["metrics"]
    metrics_b = run_b["metrics"]

    recall_a = float(metrics_a["recall"])
    recall_b = float(metrics_b["recall"])
    fa_a = float(metrics_a["false_alarm_rate"])
    fa_b = float(metrics_b["false_alarm_rate"])
    prec_a = float(metrics_a["finding_precision"])
    prec_b = float(metrics_b["finding_precision"])

    cost_a = metrics_a.get("cost_per_bug_caught")
    cost_b = metrics_b.get("cost_per_bug_caught")
    cost_a_val = float(cost_a) if cost_a is not None else None
    cost_b_val = float(cost_b) if cost_b is not None else None
    cost_delta = (cost_b_val - cost_a_val) if (cost_a_val is not None and cost_b_val is not None) else None

    return CompareReport(
        dataset=ds_a,
        run_a_path=str(run_a_path),
        run_b_path=str(run_b_path),
        recall_a=recall_a,
        recall_b=recall_b,
        recall_delta=recall_b - recall_a,
        false_alarm_a=fa_a,
        false_alarm_b=fa_b,
        false_alarm_delta=fa_b - fa_a,
        precision_a=prec_a,
        precision_b=prec_b,
        precision_delta=prec_b - prec_a,
        cost_per_bug_a=cost_a_val,
        cost_per_bug_b=cost_b_val,
        cost_per_bug_delta=cost_delta,
        counts_a={k: int(v) for k, v in run_a["counts"].items()},
        counts_b={k: int(v) for k, v in run_b["counts"].items()},
        caught_to_missed=caught_to_missed,
        missed_to_caught=missed_to_caught,
        quiet_to_flagged=quiet_to_flagged,
        flagged_to_quiet=flagged_to_quiet,
    )


def _fmt_case_list(label: str, case_ids: list[str]) -> str:
    joined = ", ".join(case_ids) if case_ids else "none"
    return f"  {label} ({len(case_ids)}): {joined}"


def format_compare_report(report: CompareReport) -> str:
    """Format a human-readable comparison with raw counts next to every percentage."""
    ca = report.counts_a
    cb = report.counts_b

    recall_raw_delta = cb["caught_buggy_cases"] - ca["caught_buggy_cases"]
    fa_raw_delta = cb["flagged_clean_cases"] - ca["flagged_clean_cases"]
    prec_raw_delta = cb["matched_findings"] - ca["matched_findings"]

    cost_a_s = f"${report.cost_per_bug_a:.4f}" if report.cost_per_bug_a is not None else "N/A"
    cost_b_s = f"${report.cost_per_bug_b:.4f}" if report.cost_per_bug_b is not None else "N/A"
    cost_d_s = f"{report.cost_per_bug_delta:+.4f}" if report.cost_per_bug_delta is not None else "N/A"

    lines = [
        f"Comparing runs on dataset: {report.dataset}",
        f"  Run A (baseline):  {report.run_a_path}",
        f"  Run B (candidate): {report.run_b_path}",
        "",
        "Metric Deltas:",
        (
            f"  Recall:            {report.recall_a * 100:.1f}% ({ca['caught_buggy_cases']}/{ca['buggy_cases']}) "
            f"-> {report.recall_b * 100:.1f}% ({cb['caught_buggy_cases']}/{cb['buggy_cases']}) "
            f"[delta: {report.recall_delta * 100:+.1f}% ({recall_raw_delta:+d})]"
        ),
        (
            f"  False-alarm rate:  {report.false_alarm_a * 100:.1f}% ({ca['flagged_clean_cases']}/{ca['clean_cases']}) "
            f"-> {report.false_alarm_b * 100:.1f}% ({cb['flagged_clean_cases']}/{cb['clean_cases']}) "
            f"[delta: {report.false_alarm_delta * 100:+.1f}% ({fa_raw_delta:+d})]"
        ),
        (
            f"  Finding precision: {report.precision_a * 100:.1f}% ({ca['matched_findings']}/{ca['total_findings']}) "
            f"-> {report.precision_b * 100:.1f}% ({cb['matched_findings']}/{cb['total_findings']}) "
            f"[delta: {report.precision_delta * 100:+.1f}% ({prec_raw_delta:+d} matched)]"
        ),
        f"  Cost per bug caught: {cost_a_s} -> {cost_b_s} [delta: {cost_d_s} USD]",
        "",
        "Flipped Cases:",
        _fmt_case_list("Caught -> Missed (regressions)", report.caught_to_missed),
        _fmt_case_list("Missed -> Caught (improvements)", report.missed_to_caught),
        _fmt_case_list("Quiet -> Flagged (new false alarms)", report.quiet_to_flagged),
        _fmt_case_list("Flagged -> Quiet (resolved false alarms)", report.flagged_to_quiet),
    ]
    return "\n".join(lines)
