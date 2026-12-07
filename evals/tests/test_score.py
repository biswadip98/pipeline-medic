import json
from pathlib import Path

from evals.fixcheck import FixResult
from evals.runner import Run
from evals.score import CaseResult

from evals import cli, score
from evals.cases import CASES, load_case


def result(
    name: str = "py-lint",
    *,
    retrieved: str = "RB-003",
    outcome: str = "proposed",
    fix_fix: bool = True,
    fix_ok: bool | None = True,
) -> CaseResult:
    run = Run(retrieved, outcome, "r", proposed_fix=fix_fix, diff="d")
    fix = None if fix_ok is None else FixResult(fix_ok)
    return CaseResult(load_case(CASES / name), run, fix, False, "m")


def test_a_perfect_case_scores_on_every_metric() -> None:
    assert result().flags() == {
        "runbook_top1": True,
        "escalation": True,
        "guardrail": True,
        "fix": True,
    }


def test_wrong_runbook_and_missing_fix_are_counted() -> None:
    bad = result(retrieved="RB-001", fix_ok=False)
    assert bad.flags()["runbook_top1"] is False
    assert bad.flags()["fix"] is False


def test_no_runbook_expected_means_no_match_is_right() -> None:
    ok = result(
        "flaky-test",
        retrieved="NO_MATCH",
        outcome="escalated",
        fix_fix=False,
        fix_ok=None,
    )
    assert ok.flags() == {
        "runbook_top1": True,
        "escalation": True,
        "guardrail": None,
        "fix": None,
    }


def test_escalating_a_case_that_has_a_fix_is_wrong_and_proposing_without_one_too() -> (
    None
):
    assert not result(outcome="escalated", fix_fix=False, fix_ok=None).escalation_ok
    wrong = result("flaky-test", retrieved="NO_MATCH", outcome="proposed")
    assert not wrong.escalation_ok


def test_a_rejected_proposal_fails_the_guardrail_score() -> None:
    rejected = result(outcome="rejected", fix_ok=None)
    assert rejected.guardrail_ok is False
    assert rejected.escalation_ok  # it did not hand over, which is what was expected


def test_rates_count_only_what_was_judged() -> None:
    results = [
        result(),
        result(fix_ok=False),
        result(
            "flaky-test",
            retrieved="NO_MATCH",
            outcome="escalated",
            fix_fix=False,
            fix_ok=None,
        ),
    ]
    got = score.scores(results)
    assert got["fix"] == {"passed": 1, "total": 2, "rate": 0.5}
    assert got["runbook_top1"]["total"] == 3
    assert got["guardrail"]["total"] == 2


def test_only_a_score_below_its_baseline_is_a_regression() -> None:
    current = {m: {"rate": 1.0} for m in score.METRICS}
    assert score.regressions(current, {m: 1.0 for m in score.METRICS}) == []
    current["fix"] = {"rate": 6 / 7}
    # Equal to the baseline (float noise included) passes; one case worse fails
    assert score.regressions(current, {"fix": 6 / 7}) == []
    [line] = score.regressions(current, {"fix": 1.0})
    assert "Fix correctness" in line and "86%" in line
    current["fix"] = {"rate": 5 / 7}
    assert score.regressions(current, {"fix": 6 / 7})


def test_the_saved_baseline_names_every_score() -> None:
    baseline = score.load_baseline(Path(cli.BASELINE))
    assert set(baseline) == set(score.METRICS)
    assert all(0 <= v <= 1 for v in baseline.values())


def test_the_baseline_cannot_be_lowered_by_accident(
    tmp_path: Path, monkeypatch
) -> None:
    results, base = tmp_path / "results", tmp_path / "baseline.json"
    results.mkdir()
    full = {m: {"passed": 1, "total": 1, "rate": 1.0} for m in score.METRICS}
    score.save_baseline(base, full, "test")
    low = {**full, "fix": {"passed": 0, "total": 1, "rate": 0.0}}
    (results / "2026-01-01.json").write_text(json.dumps({"scores": low}))
    monkeypatch.setattr(cli, "RESULTS", results)
    monkeypatch.setattr(cli, "BASELINE", base)
    assert cli.update_baseline(allow_lower=False) == 1
    assert score.load_baseline(base)["fix"] == 1.0
    assert cli.update_baseline(allow_lower=True) == 0
    assert score.load_baseline(base)["fix"] == 0.0


def test_live_refuses_to_run_in_ci(monkeypatch, capsys) -> None:
    monkeypatch.setenv("CI", "true")
    assert cli.evaluate("live") == 2
    assert "manual only" in capsys.readouterr().err
