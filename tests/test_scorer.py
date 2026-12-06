from devreview.dataset.builder import Case
from devreview.reviewer import Finding
from devreview.scorer import CaseResult, score_case


def _make_buggy_case(
    locations: list[dict],
    case_id: str = "repo_1234567890",
) -> Case:
    return Case(
        id=case_id,
        repo="repo",
        commit_sha="a" * 40,
        parent_sha="b" * 40,
        label="buggy",
        fix_sha="c" * 40,
        buggy_locations=locations,
        diff="diff --git a/app.py b/app.py",
    )


def _make_clean_case(case_id: str = "repo_0987654321") -> Case:
    return Case(
        id=case_id,
        repo="repo",
        commit_sha="d" * 40,
        parent_sha="e" * 40,
        label="clean",
        fix_sha=None,
        buggy_locations=[],
        diff="diff --git a/clean.py b/clean.py",
    )


def test_exact_line_match():
    """Paper calculation (exact line):
    Ground truth: buggy case with location app.py lines 10..12.
    Default tolerance = 3 -> match window is [10 - 3, 12 + 3] = [7, 15].
    Findings: 1 finding at app.py line 10.
    Check: same file ('app.py' == 'app.py') and 7 <= 10 <= 15 -> MATCH.
    Expected: caught=True (at least 1 match), false_alarm=False (buggy case),
    matched_findings=1, total_findings=1.
    """
    case = _make_buggy_case([{"introducing_sha": "a" * 40, "file": "app.py", "start_line": 10, "end_line": 12}])
    findings = [Finding(file="app.py", line=10, severity="high", message="Zero division")]

    res = score_case(case, findings)

    assert res == CaseResult(
        case_id=case.id,
        label="buggy",
        caught=True,
        false_alarm=False,
        matched_findings=1,
        total_findings=1,
    )


def test_within_tolerance_boundaries():
    """Paper calculation (within tolerance):
    Ground truth: buggy case with location app.py lines 20..22.
    Default tolerance = 3 -> match window is [20 - 3, 22 + 3] = [17, 25].
    Findings: 2 findings at app.py line 17 (lower edge) and line 25 (upper edge).
    Check finding 1: 17 in [17, 25] -> MATCH.
    Check finding 2: 25 in [17, 25] -> MATCH.
    Expected: caught=True, false_alarm=False, matched_findings=2, total_findings=2.
    """
    case = _make_buggy_case([{"introducing_sha": "a" * 40, "file": "app.py", "start_line": 20, "end_line": 22}])
    findings = [
        Finding(file="app.py", line=17, severity="medium", message="Lower boundary"),
        Finding(file="app.py", line=25, severity="medium", message="Upper boundary"),
    ]

    res = score_case(case, findings)

    assert res == CaseResult(
        case_id=case.id,
        label="buggy",
        caught=True,
        false_alarm=False,
        matched_findings=2,
        total_findings=2,
    )


def test_just_outside_tolerance():
    """Paper calculation (just outside tolerance):
    Ground truth: buggy case with location app.py lines 20..22.
    Default tolerance = 3 -> match window is [20 - 3, 22 + 3] = [17, 25].
    Findings: 2 findings at app.py line 16 (1 below 17) and line 26 (1 above 25).
    Check finding 1: 16 < 17 -> NO MATCH.
    Check finding 2: 26 > 25 -> NO MATCH.
    Expected: caught=False (0 matches), false_alarm=False (buggy case),
    matched_findings=0, total_findings=2.
    """
    case = _make_buggy_case([{"introducing_sha": "a" * 40, "file": "app.py", "start_line": 20, "end_line": 22}])
    findings = [
        Finding(file="app.py", line=16, severity="low", message="Too early"),
        Finding(file="app.py", line=26, severity="low", message="Too late"),
    ]

    res = score_case(case, findings)

    assert res == CaseResult(
        case_id=case.id,
        label="buggy",
        caught=False,
        false_alarm=False,
        matched_findings=0,
        total_findings=2,
    )


def test_wrong_file():
    """Paper calculation (wrong file):
    Ground truth: buggy case with location src/auth.py lines 10..15.
    Default tolerance = 3 -> line window is [7, 18].
    Findings: 1 finding at src/utils.py line 12 (line is inside [7, 18], file differs).
    Check: 'src/utils.py' != 'src/auth.py' -> NO MATCH.
    Expected: caught=False, false_alarm=False, matched_findings=0, total_findings=1.
    """
    case = _make_buggy_case([{"introducing_sha": "a" * 40, "file": "src/auth.py", "start_line": 10, "end_line": 15}])
    findings = [Finding(file="src/utils.py", line=12, severity="high", message="Wrong file")]

    res = score_case(case, findings)

    assert res == CaseResult(
        case_id=case.id,
        label="buggy",
        caught=False,
        false_alarm=False,
        matched_findings=0,
        total_findings=1,
    )


def test_no_findings_on_buggy():
    """Paper calculation (no findings on buggy / false negative):
    Ground truth: buggy case with location app.py lines 5..8.
    Findings: [] (reviewer stayed silent).
    Check: 0 findings -> 0 matches.
    Expected: caught=False (missed bug), false_alarm=False, matched_findings=0, total_findings=0.
    """
    case = _make_buggy_case([{"introducing_sha": "a" * 40, "file": "app.py", "start_line": 5, "end_line": 8}])

    res = score_case(case, [])

    assert res == CaseResult(
        case_id=case.id,
        label="buggy",
        caught=False,
        false_alarm=False,
        matched_findings=0,
        total_findings=0,
    )


def test_findings_on_clean():
    """Paper calculation (findings on clean / false alarm):
    Ground truth: clean case (label='clean', buggy_locations=[]).
    Findings: 2 findings on clean.py lines 4 and 12.
    Check: clean case has at least 1 finding -> clean case flagged (false alarm).
    No buggy locations exist -> matched_findings=0.
    Expected: caught=False, false_alarm=True, matched_findings=0, total_findings=2.
    """
    case = _make_clean_case()
    findings = [
        Finding(file="clean.py", line=4, severity="medium", message="False alarm 1"),
        Finding(file="clean.py", line=12, severity="low", message="False alarm 2"),
    ]

    res = score_case(case, findings)

    assert res == CaseResult(
        case_id=case.id,
        label="clean",
        caught=False,
        false_alarm=True,
        matched_findings=0,
        total_findings=2,
    )


def test_multiple_locations():
    """Paper calculation (multiple buggy locations):
    Ground truth: buggy case with 2 locations:
      - Loc 1: a.py lines 10..10 -> window [7, 13]
      - Loc 2: b.py lines 50..52 -> window [47, 55]
    Findings: 1 finding at b.py line 53.
    Check against Loc 1: 'b.py' != 'a.py' -> NO MATCH.
    Check against Loc 2: 'b.py' == 'b.py' and 47 <= 53 <= 55 -> MATCH.
    Because at least one location matched, the buggy case is caught.
    Expected: caught=True, false_alarm=False, matched_findings=1, total_findings=1.
    """
    case = _make_buggy_case(
        [
            {"introducing_sha": "a" * 40, "file": "a.py", "start_line": 10, "end_line": 10},
            {"introducing_sha": "a" * 40, "file": "b.py", "start_line": 50, "end_line": 52},
        ]
    )
    findings = [Finding(file="b.py", line=53, severity="high", message="Null check missing")]

    res = score_case(case, findings)

    assert res == CaseResult(
        case_id=case.id,
        label="buggy",
        caught=True,
        false_alarm=False,
        matched_findings=1,
        total_findings=1,
    )


def test_multiple_findings():
    """Paper calculation (multiple findings, partial precision):
    Ground truth: buggy case with location core.py lines 30..32 -> window [27, 35].
    Findings (3 total):
      - F1: core.py line 28 -> same file, 27 <= 28 <= 35 -> MATCH
      - F2: core.py line 99 -> same file, 99 > 35 -> NO MATCH
      - F3: other.py line 30 -> wrong file -> NO MATCH
    Check: 1 of 3 findings matched (finding precision = 1/3), at least 1 matched -> caught=True.
    Expected: caught=True, false_alarm=False, matched_findings=1, total_findings=3.
    """
    case = _make_buggy_case([{"introducing_sha": "a" * 40, "file": "core.py", "start_line": 30, "end_line": 32}])
    findings = [
        Finding(file="core.py", line=28, severity="high", message="Real bug"),
        Finding(file="core.py", line=99, severity="low", message="Noise on wrong line"),
        Finding(file="other.py", line=30, severity="medium", message="Noise on wrong file"),
    ]

    res = score_case(case, findings)

    assert res == CaseResult(
        case_id=case.id,
        label="buggy",
        caught=True,
        false_alarm=False,
        matched_findings=1,
        total_findings=3,
    )


def test_clean_case_no_findings():
    """Paper calculation (clean case with 0 findings / true negative):
    Ground truth: clean case (label='clean', buggy_locations=[]).
    Findings: [] (reviewer stayed silent).
    Check: clean case has 0 findings -> NOT flagged.
    Expected: caught=False, false_alarm=False, matched_findings=0, total_findings=0.
    """
    case = _make_clean_case()

    res = score_case(case, [])

    assert res == CaseResult(
        case_id=case.id,
        label="clean",
        caught=False,
        false_alarm=False,
        matched_findings=0,
        total_findings=0,
    )


def test_custom_tolerance_and_overlapping_locations():
    """Paper calculation (custom tolerance=0 and 1 finding overlapping 2 locations):
    Ground truth: buggy case with 2 adjacent locations in app.py:
      - Loc 1: lines 10..11
      - Loc 2: lines 12..14
    Part A (tolerance=0): Finding at app.py line 11 matches Loc 1 ([10, 11]), line 9 misses ([10, 11]).
      With [Finding(line=9)]: matched_findings=0, total_findings=1, caught=False.
    Part B (tolerance=3): 1 finding at app.py line 11 falls inside Loc 1 [7, 14] AND Loc 2 [9, 17].
      Each finding is counted at most once in matched_findings so precision <= 1.0:
      matched_findings=1, total_findings=1, caught=True.
    """
    case = _make_buggy_case(
        [
            {"introducing_sha": "a" * 40, "file": "app.py", "start_line": 10, "end_line": 11},
            {"introducing_sha": "a" * 40, "file": "app.py", "start_line": 12, "end_line": 14},
        ]
    )

    res_strict = score_case(
        case,
        [Finding(file="app.py", line=9, severity="high", message="One line before")],
        tolerance=0,
    )
    assert res_strict == CaseResult(
        case_id=case.id,
        label="buggy",
        caught=False,
        false_alarm=False,
        matched_findings=0,
        total_findings=1,
    )

    res_overlap = score_case(
        case,
        [Finding(file="app.py", line=11, severity="high", message="Overlaps both")],
        tolerance=3,
    )
    assert res_overlap == CaseResult(
        case_id=case.id,
        label="buggy",
        caught=True,
        false_alarm=False,
        matched_findings=1,
        total_findings=1,
    )
