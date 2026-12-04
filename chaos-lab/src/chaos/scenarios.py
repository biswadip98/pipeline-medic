"""Load and validate failure scenarios."""

import re
import subprocess
from dataclasses import dataclass, fields
from pathlib import Path

import yaml

SCENARIOS_DIR = Path(__file__).resolve().parents[2] / "scenarios"
SERVICES = ("catalog", "orders", "storefront")


class ScenarioError(Exception):
    """A scenario folder is missing something or breaks a rule."""


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    service: str
    expected_failing_step: str
    runbook: str
    patch: Path


def patch_paths(patch: Path) -> list[str]:
    """Return the files a patch changes, as git itself reads it."""
    result = subprocess.run(
        ["git", "apply", "--numstat", "-z", str(patch)],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise ScenarioError(f"{patch}: not a valid patch: {result.stderr.strip()}")
    return [entry.split("\t", 2)[2] for entry in result.stdout.split("\0") if entry]


def _check_patch(patch: Path, service: str) -> None:
    if not patch.is_file():
        raise ScenarioError(f"{patch}: missing")
    # A rename only reports its new name, which would hide the old one from the check below
    if re.search(r"^(rename|copy) from ", patch.read_text(), re.MULTILINE):
        raise ScenarioError(f"{patch}: renames and copies are not allowed")
    paths = patch_paths(patch)
    folder = f"services/{service}/"
    workflow = f".github/workflows/{service}.yml"
    outside = [p for p in paths if not (p.startswith(folder) or p == workflow)]
    if outside:
        raise ScenarioError(f"{patch}: changes files outside its service: {outside}")
    # Workflows are path filtered: without a change in the folder, CI never starts
    if not any(p.startswith(folder) for p in paths):
        raise ScenarioError(
            f"{patch}: must change something in {folder} or CI will not run"
        )


def load_scenario(folder: Path) -> Scenario:
    """Read one scenario folder and check it."""
    config = folder / "scenario.yaml"
    if not config.is_file():
        raise ScenarioError(f"{config}: missing")
    data = yaml.safe_load(config.read_text())
    expected = {f.name for f in fields(Scenario)} - {"patch"}
    if not isinstance(data, dict) or set(data) != expected:
        raise ScenarioError(
            f"{config}: must have exactly these keys: {sorted(expected)}"
        )
    if not all(isinstance(value, str) and value.strip() for value in data.values()):
        raise ScenarioError(f"{config}: every value must be non-empty text")
    if data["id"] != folder.name or not re.fullmatch(
        r"[a-z0-9]+(-[a-z0-9]+)*", data["id"]
    ):
        raise ScenarioError(
            f"{config}: id must be lowercase-with-dashes and match the folder"
        )
    if data["service"] not in SERVICES:
        raise ScenarioError(f"{config}: service must be one of {SERVICES}")
    if not re.fullmatch(r"RB-\d{3}|none", data["runbook"]):
        raise ScenarioError(f"{config}: runbook must look like RB-001, or be none")
    patch = folder / "change.patch"
    _check_patch(patch, data["service"])
    return Scenario(patch=patch, **data)


def load_all(root: Path = SCENARIOS_DIR) -> list[Scenario]:
    scenarios = [load_scenario(folder) for folder in root.iterdir() if folder.is_dir()]
    # Runbook order (RB-001 first, then the ones with none) is easiest to scan
    return sorted(scenarios, key=lambda s: (s.runbook, s.id))


def find(scenario_id: str, root: Path = SCENARIOS_DIR) -> Scenario:
    for scenario in load_all(root):
        if scenario.id == scenario_id:
            return scenario
    raise ScenarioError(f"unknown scenario: {scenario_id} (see `uv run chaos list`)")
