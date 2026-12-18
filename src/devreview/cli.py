"""CLI entry point for devreview.

Uses only the standard library ``argparse`` module.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Sequence

from devreview import __version__
from devreview.llm import DEFAULT_MODEL


def _load_env_file_if_needed() -> None:
    """Load GROQ_API_KEY or LLM_API_KEY from .env in cwd when not already exported."""
    if os.getenv("GROQ_API_KEY") or os.getenv("LLM_API_KEY"):
        return
    env_path = Path(".env")
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key in {"GROQ_API_KEY", "LLM_API_KEY"} and key not in os.environ:
            os.environ[key] = value.strip().strip("\"'")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="devreview",
        description="AI code reviewer that backtests itself on your repo's git history.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"devreview {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command")

    # -- dataset subcommand group --
    dataset_parser = subparsers.add_parser(
        "dataset",
        help="Build and inspect golden datasets from git history.",
    )
    dataset_subparsers = dataset_parser.add_subparsers(dest="subcommand")

    # devreview dataset build <repo> --out ...
    build_parser = dataset_subparsers.add_parser(
        "build",
        help="Build golden dataset from a git repository.",
    )
    build_parser.add_argument(
        "repo",
        help="Path to git repository",
    )
    build_parser.add_argument(
        "--out",
        required=True,
        help="Output JSONL file path",
    )
    build_parser.add_argument(
        "--max-diff-lines",
        type=int,
        default=400,
        help="Skip diffs exceeding this line count (default: 400)",
    )
    build_parser.add_argument(
        "--min-age-days",
        type=int,
        default=90,
        help="Minimum age in days for clean cases (default: 90)",
    )

    # devreview dataset audit <file> --sample 50 --seed 1
    audit_parser = dataset_subparsers.add_parser(
        "audit",
        help="Interactively audit sampled buggy cases to calculate label noise.",
    )
    audit_parser.add_argument(
        "file",
        help="Path to dataset JSONL file",
    )
    audit_parser.add_argument(
        "--repo",
        default=None,
        help="Path to git repository to display fix commit diffs",
    )
    audit_parser.add_argument(
        "--sample",
        type=int,
        default=50,
        help="Number of cases to audit (default: 50)",
    )
    audit_parser.add_argument(
        "--seed",
        type=int,
        default=1,
        help="Random seed for sampling (default: 1)",
    )
    audit_parser.add_argument(
        "--out",
        default="docs/DATASET_AUDIT.md",
        help="Path to output markdown report (default: docs/DATASET_AUDIT.md)",
    )

    # -- backtest subcommand --
    backtest_parser = subparsers.add_parser(
        "backtest",
        help="Run and compare LLM review back-tests.",
    )
    backtest_parser.add_argument(
        "dataset",
        help="Path to dataset JSONL file",
    )
    backtest_parser.add_argument(
        "--max-cost-usd",
        type=float,
        required=True,
        help="Required maximum USD spending cap",
    )
    backtest_parser.add_argument(
        "--max-tokens",
        type=int,
        required=True,
        help="Required maximum total tokens cap (input + output)",
    )
    backtest_parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of cases to evaluate",
    )
    backtest_parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Random seed for balanced sampling when --limit is set",
    )
    backtest_parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"Model ID from config/models.json (default: {DEFAULT_MODEL})",
    )
    backtest_parser.add_argument(
        "--tolerance",
        type=int,
        default=3,
        help="Line-matching tolerance in lines (default: 3)",
    )
    backtest_parser.add_argument(
        "--runs-dir",
        default="runs",
        help="Directory to write run JSON snapshots (default: runs)",
    )
    backtest_parser.add_argument(
        "--delay-seconds",
        type=float,
        default=0.0,
        help="Optional pause between cases in seconds for rate-limited free tiers",
    )
    backtest_parser.add_argument(
        "--estimate-only",
        action="store_true",
        help="Print token and cost estimate without calling the LLM",
    )
    backtest_parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Disable disk response cache (always call the LLM)",
    )
    backtest_parser.add_argument(
        "--cache-dir",
        default=".cache/devreview",
        help="Directory for cached LLM responses (default: .cache/devreview)",
    )

    # -- compare subcommand --
    compare_parser = subparsers.add_parser(
        "compare",
        help="Compare two saved run JSON files on the same dataset.",
    )
    compare_parser.add_argument("run_a", help="Baseline run JSON path")
    compare_parser.add_argument("run_b", help="Candidate run JSON path")

    return parser


def main(argv: Sequence[str] | None = None) -> None:
    """Parse arguments and dispatch. Called by the console-script entry point."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help()
        return

    if args.command == "dataset":
        subcommand = getattr(args, "subcommand", None)
        if subcommand == "build":
            from devreview.dataset.builder import build_dataset

            stats = build_dataset(
                repo_path=args.repo,
                out_path=args.out,
                max_diff_lines=args.max_diff_lines,
                min_age_days=args.min_age_days,
            )
            print(
                f"Dataset built: {stats.buggy_count} buggy, {stats.clean_count} clean, "
                f"{stats.skipped_count} skipped -> {stats.out_path}"
            )
            return

        if subcommand == "audit":
            from devreview.dataset.audit import audit_dataset

            audit_dataset(
                file_path=args.file,
                repo_path=args.repo,
                sample=args.sample,
                seed=args.seed,
                out_doc=args.out,
            )
            return

        # No subcommand given under dataset
        # Retrieve the dataset parser to print its help
        for action in parser._subparsers._actions:  # type: ignore[attr-defined]
            if isinstance(action, argparse._SubParsersAction) and "dataset" in action.choices:
                action.choices["dataset"].print_help()
                return

    if args.command == "backtest":
        from devreview.backtest import run_backtest

        _load_env_file_if_needed()
        run_backtest(
            dataset_path=args.dataset,
            max_cost_usd=args.max_cost_usd,
            max_tokens=args.max_tokens,
            limit=args.limit,
            seed=args.seed,
            model=args.model,
            tolerance=args.tolerance,
            runs_dir=args.runs_dir,
            use_cache=not args.no_cache,
            cache_dir=args.cache_dir,
            delay_seconds=args.delay_seconds,
            estimate_only=args.estimate_only,
        )
        return

    if args.command == "compare":
        from devreview.compare import DatasetMismatchError, compare_runs, format_compare_report

        try:
            report = compare_runs(args.run_a, args.run_b)
        except (DatasetMismatchError, FileNotFoundError, ValueError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            sys.exit(1)
        print(format_compare_report(report))
        return


if __name__ == "__main__":
    main()
