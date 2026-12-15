"""The accepted Python findings (D56) must carry a reason and run out."""

import importlib.util
from datetime import date, timedelta
from pathlib import Path

import pytest
from mcp_server.access import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / ".github" / "scripts" / "pip_audit_ignores.py"
spec = importlib.util.spec_from_file_location("pip_audit_ignores", SCRIPT)
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def entry(day: date, statement: str = "why") -> str:
    return f"vulnerabilities:\n  - id: PYSEC-1\n    statement: {statement}\n    expired_at: {day}\n"


def test_the_real_file_is_valid_today_and_gives_one_flag_per_finding() -> None:
    args = module.ignore_args()
    assert args[::2] == ["--ignore-vuln"] * (len(args) // 2) and len(args) >= 2


def test_a_current_entry_becomes_a_flag(tmp_path: Path) -> None:
    path = tmp_path / "i.yaml"
    path.write_text(entry(date.today() + timedelta(days=1)))
    assert module.ignore_args(path) == ["--ignore-vuln", "PYSEC-1"]


def test_an_expired_entry_fails(tmp_path: Path) -> None:
    path = tmp_path / "i.yaml"
    path.write_text(entry(date.today()))
    with pytest.raises(SystemExit, match="decide again"):
        module.ignore_args(path)


def test_an_entry_without_a_reason_fails(tmp_path: Path) -> None:
    path = tmp_path / "i.yaml"
    path.write_text(entry(date.today() + timedelta(days=1), statement='""'))
    with pytest.raises(SystemExit, match="statement"):
        module.ignore_args(path)
