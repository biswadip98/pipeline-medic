"""Print `--ignore-vuln` arguments for pip-audit from .pip-audit-ignore.yaml.

pip-audit has no end dates for accepted findings, so this adds them: an entry past
its `expired_at` makes the audit fail again and someone has to look (like
.trivyignore.yaml does for trivy, D46).
"""

import sys
from datetime import date
from pathlib import Path

import yaml

FILE = Path(__file__).resolve().parents[2] / ".pip-audit-ignore.yaml"


def ignore_args(path: Path = FILE, today: date | None = None) -> list[str]:
    today = today or date.today()
    args: list[str] = []
    for entry in yaml.safe_load(path.read_text(encoding="utf-8"))["vulnerabilities"]:
        if not entry.get("statement"):
            raise SystemExit(f"{entry['id']}: an accepted finding needs a statement")
        if entry["expired_at"] <= today:
            raise SystemExit(
                f"{entry['id']}: accepted until {entry['expired_at']}; decide again"
            )
        args += ["--ignore-vuln", entry["id"]]
    return args


if __name__ == "__main__":
    print(" ".join(ignore_args()))
    sys.exit(0)
