import json
from pathlib import Path

import pytest

from devreview.metrics import (
    compute_cost_usd,
    compute_metrics,
    format_metrics_summary,
    save_run,
)
from devreview.scorer import CaseResult


def test_compute_metrics_known_counts():
    results = [
        # Buggy 1: caught, 2 matched findings out of 3 findings
        CaseResult(
            case_id="b1",
            label="buggy",
            caught=True,
            false_alarm=False,
            matched_findings=2,
            total_findings=3,
        ),
        # Buggy 2: caught, 1 matched finding out of 1 finding
        CaseResult(
            case_id="b2",
            label="buggy",
            caught=True,
            false_alarm=False,
            matched_findings=1,
            total_findings=1,
        ),
        # Buggy 3: missed, 1 unmatched finding
        CaseResult(
            case_id="b3",
            label="buggy",
            caught=False,
            false_alarm=False,
            matched_findings=0,
            total_findings=1,
        ),
        # Buggy 4: missed, no findings
        CaseResult(
            case_id="b4",
            label="buggy",
            caught=False,
            false_alarm=False,
            matched_findings=0,
            total_findings=0,
        ),
        # Clean 1: false alarm with 2 findings
        CaseResult(
            case_id="c1",
            label="clean",
            caught=False,
            false_alarm=True,
            matched_findings=0,
            total_findings=2,
        ),
        # Clean 2..4: clean and quiet
        CaseResult(
            case_id="c2",
            label="clean",
            caught=False,
            false_alarm=False,
            matched_findings=0,
            total_findings=0,
        ),
        CaseResult(
            case_id="c3",
            label="clean",
            caught=False,
            false_alarm=False,
            matched_findings=0,
            total_findings=0,
        ),
        CaseResult(
            case_id="c4",
            label="clean",
            caught=False,
            false_alarm=False,
            matched_findings=0,
            total_findings=0,
        ),
    ]

    m = compute_metrics(
        results,
        total_input_tokens=100_000,
        total_output_tokens=25_000,
        total_cost_usd=0.015,
    )

    assert m.total_cases == 8
    assert m.buggy_cases == 4
    assert m.caught_buggy_cases == 2
    assert m.clean_cases == 4
    assert m.flagged_clean_cases == 1
    assert m.matched_findings == 3
    assert m.total_findings == 7

    assert m.recall == pytest.approx(2 / 4)
    assert m.false_alarm_rate == pytest.approx(1 / 4)
    assert m.finding_precision == pytest.approx(3 / 7)
    assert m.cost_per_bug_caught == pytest.approx(0.015 / 2)
    assert m.total_input_tokens == 100_000
    assert m.total_output_tokens == 25_000
    assert m.total_cost_usd == pytest.approx(0.015)

    summary = format_metrics_summary(m)
    assert "(2/4)" in summary
    assert "(1/4)" in summary
    assert "(3/7)" in summary


def test_compute_metrics_zero_denominators():
    m = compute_metrics([], total_input_tokens=0, total_output_tokens=0, total_cost_usd=0.0)
    assert m.total_cases == 0
    assert m.recall == 0.0
    assert m.false_alarm_rate == 0.0
    assert m.finding_precision == 0.0
    assert m.cost_per_bug_caught is None


def test_compute_cost_usd_from_config_models():
    # config/models.json lists openai/gpt-oss-20b at $0.075/M input and $0.30/M output
    cost = compute_cost_usd(
        model_id="openai/gpt-oss-20b",
        input_tokens=1_000_000,
        output_tokens=500_000,
    )
    assert cost == pytest.approx(0.075 + 0.15)


def test_compute_cost_usd_unknown_model_raises():
    with pytest.raises(ValueError, match="nonexistent/model"):
        compute_cost_usd("nonexistent/model", input_tokens=100, output_tokens=50)


def test_save_run_writes_complete_json(tmp_path: Path):
    results = [
        CaseResult(
            case_id="case_1",
            label="buggy",
            caught=True,
            false_alarm=False,
            matched_findings=1,
            total_findings=1,
        ),
        CaseResult(
            case_id="case_2",
            label="clean",
            caught=False,
            false_alarm=False,
            matched_findings=0,
            total_findings=0,
        ),
    ]

    run_path = save_run(
        model="openai/gpt-oss-20b",
        config={"dataset": "datasets/requests.jsonl", "tolerance": 3, "limit": 2},
        results=results,
        input_tokens=200_000,
        output_tokens=100_000,
        runs_dir=tmp_path,
        timestamp="2026-12-06T12-00-00Z",
    )

    assert run_path == tmp_path / "2026-12-06T12-00-00Z.json"
    assert run_path.exists()

    payload = json.loads(run_path.read_text(encoding="utf-8"))
    assert payload["model"] == "openai/gpt-oss-20b"
    assert payload["config"] == {"dataset": "datasets/requests.jsonl", "tolerance": 3, "limit": 2}
    assert payload["counts"] == {
        "total_cases": 2,
        "buggy_cases": 1,
        "caught_buggy_cases": 1,
        "clean_cases": 1,
        "flagged_clean_cases": 0,
        "matched_findings": 1,
        "total_findings": 1,
    }
    # Expected cost: 0.2M * 0.075 + 0.1M * 0.30 = 0.015 + 0.030 = 0.045
    assert payload["tokens"]["input_tokens"] == 200_000
    assert payload["tokens"]["output_tokens"] == 100_000
    assert payload["tokens"]["total_tokens"] == 300_000
    assert payload["tokens"]["total_cost_usd"] == pytest.approx(0.045)
    assert payload["metrics"]["recall"] == pytest.approx(1.0)
    assert payload["metrics"]["false_alarm_rate"] == pytest.approx(0.0)
    assert payload["metrics"]["finding_precision"] == pytest.approx(1.0)
    assert payload["metrics"]["cost_per_bug_caught"] == pytest.approx(0.045)
    assert len(payload["results"]) == 2
    assert payload["results"][0]["case_id"] == "case_1"
