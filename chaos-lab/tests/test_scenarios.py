import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from chaos.scenarios import SCENARIOS_DIR, ScenarioError, find, load_all, load_scenario

SCENARIOS = load_all()


def test_the_ten_scenarios_load_with_their_runbooks() -> None:
    assert {s.id: s.runbook for s in SCENARIOS} == {
        "py-missing-dep": "RB-001",
        "py-test-failure": "RB-002",
        "py-lint": "RB-003",
        "py-dep-conflict": "RB-004",
        "docker-bad-base": "RB-005",
        "missing-env": "RB-006",
        "npm-lock-drift": "RB-007",
        "ts-compile": "RB-008",
        "flaky-test": "none",
        "workflow-bad-action": "none",
    }


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.id)
def test_patch_applies_cleanly(scenario, shoplite_main: Path) -> None:
    result = subprocess.run(
        ["git", "apply", "--check", str(scenario.patch)],
        cwd=shoplite_main,
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.id)
def test_expected_step_exists_in_workflow(scenario, shoplite_main: Path) -> None:
    path = shoplite_main / ".github/workflows" / f"{scenario.service}.yml"
    steps = yaml.safe_load(path.read_text())["jobs"]["ci"]["steps"]
    # "Set up job" is GitHub's own first step, where actions are downloaded
    assert scenario.expected_failing_step in {"Set up job", *(s["name"] for s in steps)}


@pytest.fixture
def broken(tmp_path: Path) -> Path:
    """A copy of one good scenario that a test can damage."""
    folder = tmp_path / "py-lint"
    shutil.copytree(SCENARIOS_DIR / "py-lint", folder)
    return folder


def edit_config(folder: Path, **changes: str | None) -> None:
    config = folder / "scenario.yaml"
    data = yaml.safe_load(config.read_text()) | changes
    config.write_text(yaml.safe_dump({k: v for k, v in data.items() if v is not None}))


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"title": None}, "exactly these keys"),
        ({"extra": "x"}, "exactly these keys"),
        ({"title": " "}, "non-empty"),
        ({"id": "other"}, "match the folder"),
        ({"service": "payments"}, "service must be"),
        ({"runbook": "RB1"}, "runbook must"),
        ({"service": "orders"}, "outside its service"),
    ],
)
def test_bad_config_is_rejected(broken: Path, changes: dict, message: str) -> None:
    edit_config(broken, **changes)
    with pytest.raises(ScenarioError, match=message):
        load_scenario(broken)


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        (None, "missing"),
        ("not a patch\n", "not a valid patch"),
        (
            (
                "--- a/.github/workflows/catalog.yml\n+++ b/.github/workflows/catalog.yml\n"
                "@@ -1 +1 @@\n-name: catalog\n+name: x\n"
            ),
            "CI will not run",
        ),
        (
            (
                "diff --git a/x b/services/catalog/x\nsimilarity index 100%\n"
                "rename from x\nrename to services/catalog/x\n"
            ),
            "renames",
        ),
    ],
)
def test_bad_patch_is_rejected(broken: Path, patch: str | None, message: str) -> None:
    target = broken / "change.patch"
    target.unlink()
    if patch is not None:
        target.write_text(patch)
    with pytest.raises(ScenarioError, match=message):
        load_scenario(broken)


def test_unknown_id() -> None:
    with pytest.raises(ScenarioError, match="unknown scenario"):
        find("nope")
