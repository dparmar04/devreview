"""Scorer module: matches reviewer findings against ground-truth dataset cases."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Literal

from devreview.dataset.builder import Case
from devreview.reviewer import Finding


@dataclass(frozen=True)
class CaseResult:
    """Scoring outcome for a single evaluated case."""

    case_id: str
    label: Literal["buggy", "clean"]
    caught: bool
    false_alarm: bool
    matched_findings: int
    total_findings: int


def _normalize_path(path: str) -> str:
    """Normalize slash direction and leading './' for consistent file path comparison."""
    return PurePosixPath(path.replace("\\", "/")).as_posix()


def _finding_matches_location(finding: Finding, location: Mapping[str, Any], tolerance: int) -> bool:
    """Return True if *finding* hits *location* within +-*tolerance* lines in the same file."""
    finding_file = _normalize_path(finding.file)
    loc_file = _normalize_path(str(location["file"]))
    if finding_file != loc_file:
        return False

    start_line = int(location["start_line"])
    end_line = int(location["end_line"])
    return (start_line - tolerance) <= finding.line <= (end_line + tolerance)


def score_case(
    case: Case | Mapping[str, Any],
    findings: Sequence[Finding],
    tolerance: int = 3,
) -> CaseResult:
    """Grade *findings* against a ground-truth *case*.

    Rules (matching ``docs/phases/PHASE-2.md``):
    - A finding matches a buggy location if the file is the same and
      ``start_line - tolerance <= line <= end_line + tolerance``.
    - Buggy case caught = at least one finding matches a buggy location.
    - Clean case flagged (false alarm) = at least one finding on a clean case.
    - ``matched_findings`` counts findings that match at least one buggy location.
    """
    if tolerance < 0:
        raise ValueError(f"tolerance must be non-negative, got {tolerance}")

    case_id = str(case["id"])
    label = case["label"]
    if label not in ("buggy", "clean"):
        raise ValueError(f"Invalid case label: {label!r}. Expected 'buggy' or 'clean'.")

    total_findings = len(findings)
    if label == "clean":
        return CaseResult(
            case_id=case_id,
            label="clean",
            caught=False,
            false_alarm=total_findings > 0,
            matched_findings=0,
            total_findings=total_findings,
        )

    buggy_locations = case["buggy_locations"]
    matched_findings = sum(
        1 for f in findings if any(_finding_matches_location(f, loc, tolerance) for loc in buggy_locations)
    )
    return CaseResult(
        case_id=case_id,
        label="buggy",
        caught=matched_findings > 0,
        false_alarm=False,
        matched_findings=matched_findings,
        total_findings=total_findings,
    )
