"""What the agent and the RAG index may read (D20).

An allowlist: anything not named here is refused. docs/ and chaos-lab/ hold the
answer key, so a prompt asking the model to stay out is not enough.
"""

import os
from pathlib import Path

SHOPLITE_REPO = "biswadip98/shoplite"
PROJECT_ROOT = Path(__file__).resolve().parents[3]


class AccessDenied(Exception):
    """The path or repository is not on the allowlist."""


def _contains(folder: Path, path: Path) -> bool:
    # samefile, not text comparison: macOS ignores upper and lower case
    return any(parent.samefile(folder) for parent in (path, *path.parents))


class Allowlist:
    def __init__(self, shoplite: Path, project: Path = PROJECT_ROOT) -> None:
        project = project.resolve()
        shoplite = shoplite.resolve()
        runbooks = project / "runbooks"
        if not shoplite.is_dir():
            raise AccessDenied(f"shoplite clone not found: {shoplite}")
        # A wrong SHOPLITE_DIR must not open up this repository
        if _contains(project, shoplite) or _contains(shoplite, project):
            raise AccessDenied(f"shoplite must be outside {project}: {shoplite}")
        if runbooks.resolve() != runbooks:
            raise AccessDenied(f"{runbooks} must not be a link to another folder")
        self.shoplite = shoplite
        self.runbooks = runbooks
        self.roots = (shoplite, runbooks)

    @classmethod
    def from_env(cls) -> "Allowlist":
        default = PROJECT_ROOT.parent / "shoplite"
        return cls(Path(os.environ.get("SHOPLITE_DIR") or default))

    def resolve(self, path: Path) -> Path:
        """Return the real location of an allowed path, or raise AccessDenied."""
        if not path.is_absolute():
            raise AccessDenied(f"path must be absolute: {path}")
        # Resolve first, so that ".." and links cannot lead outside
        real = path.resolve()
        for root in self.roots:
            if real.is_relative_to(root):
                parts = real.relative_to(root).parts
                if ".git" not in (part.lower() for part in parts):
                    return real
        raise AccessDenied(f"not on the allowlist: {path}")

    def read_text(self, path: Path) -> str:
        return self.resolve(path).read_text(encoding="utf-8")


def require_repo(repo: str) -> str:
    """Check a GitHub "owner/name" before any API call that reads from it."""
    if repo != SHOPLITE_REPO:
        raise AccessDenied(f"repository not on the allowlist: {repo}")
    return repo
