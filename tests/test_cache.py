import io
import json
import subprocess
import sys
from pathlib import Path

from devreview.backtest import run_backtest
from devreview.cache import CachedLLM, ResponseCache, make_cache_key
from devreview.llm import FakeLLM


def _write_sample_dataset(path: Path) -> Path:
    records = [
        {
            "id": "repo_bug_0",
            "repo": "repo",
            "commit_sha": "a" * 40,
            "parent_sha": "b" * 40,
            "label": "buggy",
            "fix_sha": "c" * 40,
            "buggy_locations": [
                {
                    "introducing_sha": "a" * 40,
                    "file": "app.py",
                    "start_line": 10,
                    "end_line": 12,
                }
            ],
            "diff": "--- a/app.py\n+++ b/app.py\n@@ -10,1 +10,1 @@\n+x = 1 / 0\n",
        },
        {
            "id": "repo_clean_0",
            "repo": "repo",
            "commit_sha": "d" * 40,
            "parent_sha": "e" * 40,
            "label": "clean",
            "fix_sha": None,
            "buggy_locations": [],
            "diff": "--- a/clean.py\n+++ b/clean.py\n@@ -1,1 +1,1 @@\n+x = 1\n",
        },
    ]
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
    return path


def test_make_cache_key_sensitivity():
    base = make_cache_key(model_id="openai/gpt-oss-20b", prompt="review this", diff="+a", system="sys")
    same = make_cache_key(model_id="openai/gpt-oss-20b", prompt="review this", diff="+a", system="sys")
    assert base == same

    diff_prompt = make_cache_key(model_id="openai/gpt-oss-20b", prompt="review carefully!", diff="+a", system="sys")
    diff_model = make_cache_key(model_id="openai/gpt-oss-120b", prompt="review this", diff="+a", system="sys")
    diff_diff = make_cache_key(model_id="openai/gpt-oss-20b", prompt="review this", diff="+b", system="sys")
    diff_system = make_cache_key(model_id="openai/gpt-oss-20b", prompt="review this", diff="+a", system="other sys")

    assert len({base, diff_prompt, diff_model, diff_diff, diff_system}) == 5


def test_cached_llm_hit_returns_identical_text_zero_cost_and_invalidates_on_prompt_change(tmp_path: Path):
    cache = ResponseCache(tmp_path / "cache")
    inner1 = FakeLLM(responses=['[{"file": "app.py", "line": 10, "severity": "high", "message": "Div by zero"}]'])
    cached1 = CachedLLM(inner=inner1, cache=cache, model="openai/gpt-oss-20b")

    res1 = cached1.complete(prompt="Review <diff>+1/0</diff>", system="Sys", diff="+1/0")
    assert len(inner1.history) == 1
    assert res1.input_tokens > 0
    assert res1.output_tokens > 0
    assert cached1.misses == 1
    assert cached1.hits == 0

    # Second identical request: empty FakeLLM proves ZERO calls made to inner LLM!
    inner2 = FakeLLM(responses=[])
    cached2 = CachedLLM(inner=inner2, cache=cache, model="openai/gpt-oss-20b")
    res2 = cached2.complete(prompt="Review <diff>+1/0</diff>", system="Sys", diff="+1/0")

    assert res2.text == res1.text
    assert res2.input_tokens == 0
    assert res2.output_tokens == 0
    assert len(inner2.history) == 0
    assert cached2.hits == 1
    assert cached2.misses == 0

    # Changing the prompt text invalidates the cache entry and triggers a fresh LLM call
    inner3 = FakeLLM(responses=["[]"])
    cached3 = CachedLLM(inner=inner3, cache=cache, model="openai/gpt-oss-20b")
    res3 = cached3.complete(prompt="Different prompt <diff>+1/0</diff>", system="Sys", diff="+1/0")

    assert res3.text == "[]"
    assert len(inner3.history) == 1
    assert cached3.misses == 1
    assert cached3.hits == 0


def test_backtest_second_run_uses_cache_with_zero_llm_calls_and_identical_results(tmp_path: Path):
    ds = _write_sample_dataset(tmp_path / "ds.jsonl")
    cache_dir = tmp_path / ".cache"
    runs_dir = tmp_path / "runs"

    llm1 = FakeLLM(
        responses=[
            '[{"file": "app.py", "line": 10, "severity": "high", "message": "Bug"}]',
            "[]",
        ]
    )
    summary1 = run_backtest(
        dataset_path=ds,
        max_cost_usd=1.0,
        max_tokens=100_000,
        runs_dir=runs_dir,
        cache_dir=cache_dir,
        use_cache=True,
        llm_client=llm1,
        output=io.StringIO(),
    )
    assert len(llm1.history) == 2
    assert summary1.cache_misses == 2
    assert summary1.cache_hits == 0
    assert summary1.metrics.recall == 1.0
    assert summary1.metrics.total_cost_usd > 0

    # Run 2 with empty FakeLLM: zero LLM calls, $0 cost, identical per-case results!
    llm2 = FakeLLM(responses=[])
    out2 = io.StringIO()
    summary2 = run_backtest(
        dataset_path=ds,
        max_cost_usd=1.0,
        max_tokens=100_000,
        runs_dir=runs_dir,
        cache_dir=cache_dir,
        use_cache=True,
        llm_client=llm2,
        output=out2,
    )
    assert len(llm2.history) == 0
    assert summary2.cache_hits == 2
    assert summary2.cache_misses == 0
    assert summary2.results == summary1.results
    assert summary2.metrics.recall == summary1.metrics.recall
    assert summary2.metrics.false_alarm_rate == summary1.metrics.false_alarm_rate
    assert summary2.metrics.finding_precision == summary1.metrics.finding_precision
    assert summary2.metrics.total_input_tokens == 0
    assert summary2.metrics.total_output_tokens == 0
    assert summary2.metrics.total_cost_usd == 0.0


def test_backtest_no_cache_bypasses_cached_responses(tmp_path: Path):
    ds = _write_sample_dataset(tmp_path / "ds.jsonl")
    cache_dir = tmp_path / ".cache"
    runs_dir = tmp_path / "runs"

    # Populate cache first
    llm1 = FakeLLM(
        responses=[
            '[{"file": "app.py", "line": 10, "severity": "high", "message": "Bug"}]',
            "[]",
        ]
    )
    run_backtest(
        dataset_path=ds,
        max_cost_usd=1.0,
        max_tokens=100_000,
        runs_dir=runs_dir,
        cache_dir=cache_dir,
        use_cache=True,
        llm_client=llm1,
        output=io.StringIO(),
    )

    # With use_cache=False (--no-cache), it MUST call llm2 instead of replaying cache
    llm2 = FakeLLM(responses=["[]", "[]"])
    summary2 = run_backtest(
        dataset_path=ds,
        max_cost_usd=1.0,
        max_tokens=100_000,
        runs_dir=runs_dir,
        cache_dir=cache_dir,
        use_cache=False,
        llm_client=llm2,
        output=io.StringIO(),
    )
    assert len(llm2.history) == 2
    assert summary2.metrics.recall == 0.0


def test_cli_backtest_help_lists_no_cache_and_gitignore_excludes_cache():
    res = subprocess.run(
        [sys.executable, "-m", "devreview", "backtest", "--help"],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0
    assert "--no-cache" in res.stdout

    gitignore_lines = [line.strip() for line in Path(".gitignore").read_text(encoding="utf-8").splitlines()]
    assert ".cache/" in gitignore_lines
