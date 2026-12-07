import json
from datetime import date
from pathlib import Path

from evals import report, score

from .test_score import result


def card(
    day: str, results, mode: str = "offline", baseline=None, failures=None
) -> dict:
    current = score.scores(results)
    return report.build(
        mode,
        date.fromisoformat(day),
        "abc12345",
        results,
        current,
        baseline or {m: 1.0 for m in score.METRICS},
        failures or [],
        None,
    )


def test_the_previous_run_is_the_newest_earlier_one_of_the_same_mode(
    tmp_path: Path,
) -> None:
    for name in ("2026-01-01", "2026-01-05", "2026-01-09", "2026-01-03-live"):
        (tmp_path / f"{name}.json").write_text(
            json.dumps({"date": name[:10], "mode": "x"})
        )
    assert (
        report.previous_run(tmp_path, "offline", "2026-01-07")["date"] == "2026-01-05"
    )
    assert (
        report.previous_run(tmp_path, "live", "2026-01-07-live")["date"] == "2026-01-03"
    )
    assert report.previous_run(tmp_path, "offline", "2026-01-01") is None


def test_the_scorecard_shows_the_change_since_the_previous_run() -> None:
    before = card("2026-01-01", [result(fix_ok=False)])
    now = card("2026-01-02", [result()])
    now["previous"] = "2026-01-01"
    text = report.markdown(now, before)
    assert "| Fix correctness | 100% | 1/1 | 100% | 0% | +100 pts |" in text
    assert "`py-lint` Fix correctness: **FAIL** -> pass" in text


def test_a_first_run_says_so() -> None:
    text = report.markdown(card("2026-01-01", [result()]), None)
    assert "this is the first run" in text and "Changed since" not in text


def test_a_drop_below_the_baseline_is_named() -> None:
    bad = card(
        "2026-01-01",
        [result(fix_ok=False)],
        failures=["Fix correctness: 0% is below the baseline 100%"],
    )
    assert "Below the baseline" in report.markdown(bad, None)


def test_notes_show_a_stale_recording_and_a_failed_step() -> None:
    from evals.fixcheck import FixResult

    r = result()
    stale = type(r)(r.case, r.run, FixResult(False, problem="pytest"), True, "m")
    text = report.markdown(card("2026-01-01", [stale]), None)
    assert "stale" in text and "fix failed at: pytest" in text


def test_files_are_written_next_to_each_other(tmp_path: Path) -> None:
    c = card("2026-01-01", [result()])
    report.write(tmp_path, "2026-01-01", c, "text")
    assert (
        json.loads((tmp_path / "2026-01-01.json").read_text())["commit"] == "abc12345"
    )
    assert (tmp_path / "2026-01-01.md").read_text() == "text"
