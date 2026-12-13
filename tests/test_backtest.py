import io
import json
import subprocess
import sys
from pathlib import Path

from devreview.backtest import load_cases, run_backtest
from devreview.llm import FakeLLM


def _write_sample_dataset(path: Path, count_buggy: int = 2, count_clean: int = 2) -> Path:
    records = []
    for i in range(count_buggy):
        records.append(
            {
                "id": f"repo_bug_{i}",
                "repo": "repo",
                "commit_sha": f"{i:040x}",
                "parent_sha": f"{i + 100:040x}",
                "label": "buggy",
                "fix_sha": f"{i + 200:040x}",
                "buggy_locations": [
                    {
                        "introducing_sha": f"{i:040x}",
                        "file": "app.py",
                        "start_line": 10,
                        "end_line": 12,
                    }
                ],
                "diff": f"--- a/app.py\n+++ b/app.py\n@@ -10,1 +10,1 @@\n+x = {i}\n",
            }
        )
    for j in range(count_clean):
        records.append(
            {
                "id": f"repo_clean_{j}",
                "repo": "repo",
                "commit_sha": f"{j + 300:040x}",
                "parent_sha": f"{j + 400:040x}",
                "label": "clean",
                "fix_sha": None,
                "buggy_locations": [],
                "diff": f"--- a/clean.py\n+++ b/clean.py\n@@ -1,1 +1,1 @@\n+y = {j}\n",
            }
        )
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
    return path


def test_cli_requires_both_max_cost_and_max_tokens(tmp_path: Path):
    ds = _write_sample_dataset(tmp_path / "ds.jsonl", 1, 1)

    # Missing both
    res1 = subprocess.run(
        [sys.executable, "-m", "devreview", "backtest", str(ds)],
        capture_output=True,
        text=True,
    )
    assert res1.returncode != 0

    # Missing --max-tokens
    res2 = subprocess.run(
        [sys.executable, "-m", "devreview", "backtest", str(ds), "--max-cost-usd", "1.0"],
        capture_output=True,
        text=True,
    )
    assert res2.returncode != 0

    # Missing --max-cost-usd
    res3 = subprocess.run(
        [sys.executable, "-m", "devreview", "backtest", str(ds), "--max-tokens", "1000"],
        capture_output=True,
        text=True,
    )
    assert res3.returncode != 0


def test_run_backtest_end_to_end_with_fake_llm(tmp_path: Path):
    ds = _write_sample_dataset(tmp_path / "ds.jsonl", count_buggy=2, count_clean=2)
    runs_dir = tmp_path / "runs"

    # Buggy 0 caught (line 11 in [7,15]), Buggy 1 missed ([]), Clean 0 flagged, Clean 1 quiet
    llm = FakeLLM(
        responses=[
            '[{"file": "app.py", "line": 11, "severity": "high", "message": "Bug!"}]',
            "[]",
            '[{"file": "clean.py", "line": 1, "severity": "low", "message": "False alarm"}]',
            "[]",
        ]
    )

    buf = io.StringIO()
    summary = run_backtest(
        dataset_path=ds,
        max_cost_usd=1.0,
        max_tokens=100_000,
        limit=4,
        runs_dir=runs_dir,
        cache_dir=tmp_path / ".cache",
        llm_client=llm,
        output=buf,
    )

    out_text = buf.getvalue()
    assert "estimate" in out_text.lower()
    assert "(1/2)" in out_text
    assert summary.stopped_reason is None
    assert summary.cases_evaluated == 4
    assert summary.metrics.recall == 0.5
    assert summary.metrics.false_alarm_rate == 0.5
    assert summary.metrics.finding_precision == 0.5
    assert summary.run_path.exists()

    saved = json.loads(summary.run_path.read_text(encoding="utf-8"))
    assert saved["counts"]["caught_buggy_cases"] == 1
    assert saved["counts"]["flagged_clean_cases"] == 1
    assert len(saved["results"]) == 4


def test_run_backtest_stops_cleanly_at_max_tokens(tmp_path: Path):
    ds = _write_sample_dataset(tmp_path / "ds.jsonl", count_buggy=2, count_clean=2)
    runs_dir = tmp_path / "runs"
    llm = FakeLLM(responses=["[]", "[]", "[]", "[]"])

    buf = io.StringIO()
    summary = run_backtest(
        dataset_path=ds,
        max_cost_usd=10.0,
        max_tokens=10,  # First call uses >10 tokens; should stop before case 2
        limit=4,
        runs_dir=runs_dir,
        cache_dir=tmp_path / ".cache",
        llm_client=llm,
        output=buf,
    )

    assert summary.cases_evaluated == 1
    assert len(llm.history) == 1
    assert summary.stopped_reason is not None
    assert "max_tokens" in summary.stopped_reason
    assert "max_tokens" in buf.getvalue()
    assert summary.run_path.exists()


def test_run_backtest_stops_cleanly_at_max_cost(tmp_path: Path):
    ds = _write_sample_dataset(tmp_path / "ds.jsonl", count_buggy=2, count_clean=2)
    runs_dir = tmp_path / "runs"
    llm = FakeLLM(responses=["[]", "[]", "[]", "[]"])

    buf = io.StringIO()
    summary = run_backtest(
        dataset_path=ds,
        max_cost_usd=0.000001,  # Exceeded by the very first case
        max_tokens=1_000_000,
        limit=4,
        runs_dir=runs_dir,
        cache_dir=tmp_path / ".cache",
        llm_client=llm,
        output=buf,
    )

    assert summary.cases_evaluated == 1
    assert len(llm.history) == 1
    assert summary.stopped_reason is not None
    assert "max_cost_usd" in summary.stopped_reason
    assert "max_cost_usd" in buf.getvalue()
    assert summary.run_path.exists()


def test_run_backtest_estimate_only_makes_no_calls(tmp_path: Path):
    ds = _write_sample_dataset(tmp_path / "ds.jsonl", count_buggy=2, count_clean=2)
    runs_dir = tmp_path / "runs"
    llm = FakeLLM(responses=["[]"])

    buf = io.StringIO()
    summary = run_backtest(
        dataset_path=ds,
        max_cost_usd=1.0,
        max_tokens=100_000,
        limit=4,
        runs_dir=runs_dir,
        cache_dir=tmp_path / ".cache",
        llm_client=llm,
        estimate_only=True,
        output=buf,
    )

    assert len(llm.history) == 0
    assert summary.cases_evaluated == 0
    assert "estimate" in buf.getvalue().lower()


def test_load_cases_balanced_sampling_with_seed(tmp_path: Path):
    ds = _write_sample_dataset(tmp_path / "ds.jsonl", count_buggy=10, count_clean=20)
    sampled = load_cases(ds, limit=6, seed=1)
    assert len(sampled) == 6
    buggy = [c for c in sampled if c.label == "buggy"]
    clean = [c for c in sampled if c.label == "clean"]
    assert len(buggy) == 3
    assert len(clean) == 3


def test_run_backtest_handles_parsing_error_and_continues(tmp_path: Path):
    ds = _write_sample_dataset(tmp_path / "ds.jsonl", count_buggy=1, count_clean=1)
    runs_dir = tmp_path / "runs"
    # Case 0 fails JSON parsing 3 times (initial + 2 retries), Case 1 succeeds
    llm = FakeLLM(
        responses=[
            "garbage 1",
            "garbage 2",
            "garbage 3",
            "[]",
        ]
    )

    buf = io.StringIO()
    summary = run_backtest(
        dataset_path=ds,
        max_cost_usd=1.0,
        max_tokens=100_000,
        runs_dir=runs_dir,
        cache_dir=tmp_path / ".cache",
        llm_client=llm,
        output=buf,
    )

    assert summary.cases_evaluated == 2
    assert summary.parse_errors == 1
    assert len(llm.history) == 4
