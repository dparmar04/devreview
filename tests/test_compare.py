import subprocess
import sys
from pathlib import Path

import pytest

from devreview.compare import DatasetMismatchError, compare_runs, format_compare_report
from devreview.metrics import save_run
from devreview.scorer import CaseResult


def _make_run_file(
    tmp_path: Path,
    name: str,
    *,
    dataset: str,
    results: list[CaseResult],
    input_tokens: int = 100_000,
    output_tokens: int = 50_000,
) -> Path:
    return save_run(
        model="openai/gpt-oss-20b",
        config={"dataset": dataset, "limit": len(results), "tolerance": 3},
        results=results,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        runs_dir=tmp_path,
        timestamp=name,
    )


def test_compare_improved_run(tmp_path: Path):
    run_a = _make_run_file(
        tmp_path,
        "run_a",
        dataset="datasets/requests.jsonl",
        results=[
            CaseResult("b1", "buggy", caught=True, false_alarm=False, matched_findings=1, total_findings=1),
            CaseResult("b2", "buggy", caught=False, false_alarm=False, matched_findings=0, total_findings=0),
            CaseResult("c1", "clean", caught=False, false_alarm=True, matched_findings=0, total_findings=1),
            CaseResult("c2", "clean", caught=False, false_alarm=False, matched_findings=0, total_findings=0),
        ],
    )
    # Candidate improves: b2 becomes caught (missed -> caught), c1 becomes quiet (flagged -> quiet)
    run_b = _make_run_file(
        tmp_path,
        "run_b",
        dataset="datasets/requests.jsonl",
        results=[
            CaseResult("b1", "buggy", caught=True, false_alarm=False, matched_findings=1, total_findings=1),
            CaseResult("b2", "buggy", caught=True, false_alarm=False, matched_findings=1, total_findings=1),
            CaseResult("c1", "clean", caught=False, false_alarm=False, matched_findings=0, total_findings=0),
            CaseResult("c2", "clean", caught=False, false_alarm=False, matched_findings=0, total_findings=0),
        ],
    )

    report = compare_runs(run_a, run_b)
    assert report.recall_a == pytest.approx(0.5)
    assert report.recall_b == pytest.approx(1.0)
    assert report.recall_delta == pytest.approx(0.5)
    assert report.false_alarm_a == pytest.approx(0.5)
    assert report.false_alarm_b == pytest.approx(0.0)
    assert report.false_alarm_delta == pytest.approx(-0.5)
    assert report.missed_to_caught == ["b2"]
    assert report.caught_to_missed == []
    assert report.flagged_to_quiet == ["c1"]
    assert report.quiet_to_flagged == []

    text = format_compare_report(report)
    assert "(1/2)" in text
    assert "(2/2)" in text
    assert "b2" in text
    assert "c1" in text


def test_compare_worse_run(tmp_path: Path):
    run_a = _make_run_file(
        tmp_path,
        "run_a",
        dataset="datasets/requests.jsonl",
        results=[
            CaseResult("b1", "buggy", caught=True, false_alarm=False, matched_findings=1, total_findings=1),
            CaseResult("b2", "buggy", caught=True, false_alarm=False, matched_findings=1, total_findings=1),
            CaseResult("c1", "clean", caught=False, false_alarm=False, matched_findings=0, total_findings=0),
            CaseResult("c2", "clean", caught=False, false_alarm=False, matched_findings=0, total_findings=0),
        ],
    )
    # Candidate gets worse: b2 regresses (caught -> missed), c2 triggers a new false alarm (quiet -> flagged)
    run_b = _make_run_file(
        tmp_path,
        "run_b",
        dataset="datasets/requests.jsonl",
        results=[
            CaseResult("b1", "buggy", caught=True, false_alarm=False, matched_findings=1, total_findings=1),
            CaseResult("b2", "buggy", caught=False, false_alarm=False, matched_findings=0, total_findings=1),
            CaseResult("c1", "clean", caught=False, false_alarm=False, matched_findings=0, total_findings=0),
            CaseResult("c2", "clean", caught=False, false_alarm=True, matched_findings=0, total_findings=2),
        ],
    )

    report = compare_runs(run_a, run_b)
    assert report.recall_delta == pytest.approx(-0.5)
    assert report.false_alarm_delta == pytest.approx(0.5)
    assert report.caught_to_missed == ["b2"]
    assert report.missed_to_caught == []
    assert report.quiet_to_flagged == ["c2"]
    assert report.flagged_to_quiet == []

    text = format_compare_report(report)
    assert "b2" in text
    assert "c2" in text


def test_compare_identical_runs(tmp_path: Path):
    results = [
        CaseResult("b1", "buggy", caught=True, false_alarm=False, matched_findings=1, total_findings=1),
        CaseResult("c1", "clean", caught=False, false_alarm=False, matched_findings=0, total_findings=0),
    ]
    run_a = _make_run_file(tmp_path, "run_a", dataset="datasets/requests.jsonl", results=results)
    run_b = _make_run_file(tmp_path, "run_b", dataset="datasets/requests.jsonl", results=results)

    report = compare_runs(run_a, run_b)
    assert report.recall_delta == pytest.approx(0.0)
    assert report.false_alarm_delta == pytest.approx(0.0)
    assert report.precision_delta == pytest.approx(0.0)
    assert report.cost_per_bug_delta == pytest.approx(0.0)
    assert report.caught_to_missed == []
    assert report.missed_to_caught == []
    assert report.quiet_to_flagged == []
    assert report.flagged_to_quiet == []


def test_compare_mismatched_datasets_raises_and_cli_exits_nonzero(tmp_path: Path):
    run_a = _make_run_file(
        tmp_path,
        "run_a",
        dataset="datasets/requests.jsonl",
        results=[CaseResult("b1", "buggy", caught=True, false_alarm=False, matched_findings=1, total_findings=1)],
    )
    run_b = _make_run_file(
        tmp_path,
        "run_b",
        dataset="datasets/other_repo.jsonl",
        results=[CaseResult("b1", "buggy", caught=True, false_alarm=False, matched_findings=1, total_findings=1)],
    )

    with pytest.raises(DatasetMismatchError, match="dataset"):
        compare_runs(run_a, run_b)

    proc = subprocess.run(
        [sys.executable, "-m", "devreview", "compare", str(run_a), str(run_b)],
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0
    assert "dataset" in proc.stderr.lower()


def test_compare_mismatched_case_sets_raises(tmp_path: Path):
    run_a = _make_run_file(
        tmp_path,
        "run_a",
        dataset="datasets/requests.jsonl",
        results=[CaseResult("b1", "buggy", caught=True, false_alarm=False, matched_findings=1, total_findings=1)],
    )
    run_b = _make_run_file(
        tmp_path,
        "run_b",
        dataset="datasets/requests.jsonl",
        results=[CaseResult("b2", "buggy", caught=False, false_alarm=False, matched_findings=0, total_findings=0)],
    )

    with pytest.raises(DatasetMismatchError, match="cases"):
        compare_runs(run_a, run_b)


def test_cli_compare_success(tmp_path: Path):
    run_a = _make_run_file(
        tmp_path,
        "run_a",
        dataset="datasets/requests.jsonl",
        results=[
            CaseResult("b1", "buggy", caught=False, false_alarm=False, matched_findings=0, total_findings=0),
            CaseResult("c1", "clean", caught=False, false_alarm=False, matched_findings=0, total_findings=0),
        ],
    )
    run_b = _make_run_file(
        tmp_path,
        "run_b",
        dataset="datasets/requests.jsonl",
        results=[
            CaseResult("b1", "buggy", caught=True, false_alarm=False, matched_findings=1, total_findings=1),
            CaseResult("c1", "clean", caught=False, false_alarm=False, matched_findings=0, total_findings=0),
        ],
    )

    proc = subprocess.run(
        [sys.executable, "-m", "devreview", "compare", str(run_a), str(run_b)],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0
    assert "Recall" in proc.stdout
    assert "b1" in proc.stdout
