from pathlib import Path

import pytest
from mcp_server.access import (
    PROJECT_ROOT,
    SHOPLITE_REPO,
    AccessDenied,
    Allowlist,
    require_repo,
)


def write(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@pytest.fixture
def folders(tmp_path: Path) -> tuple[Path, Path]:
    """A stand-in project and shoplite clone, side by side."""
    project, shoplite = tmp_path / "pipeline-medic", tmp_path / "shoplite"
    write(project / "docs" / "chaos-results.md", "answers")
    write(project / "chaos-lab" / "scenarios" / "a" / "scenario.yaml", "answers")
    write(project / "runbooks" / "RB-001.md", "runbook")
    write(shoplite / "app.py", "code")
    write(shoplite / ".git" / "config")
    return project, shoplite


def test_shoplite_and_runbooks_can_be_read(folders: tuple[Path, Path]) -> None:
    project, shoplite = folders
    allowed = Allowlist(shoplite, project)
    assert allowed.read_text(shoplite / "app.py") == "code"
    assert allowed.read_text(project / "runbooks" / "RB-001.md") == "runbook"


@pytest.mark.parametrize(
    "path",
    [
        "pipeline-medic/docs/chaos-results.md",
        "pipeline-medic/chaos-lab/scenarios/a/scenario.yaml",
        "pipeline-medic/runbooks/../docs/chaos-results.md",
        "shoplite/../pipeline-medic/docs/chaos-results.md",
        "shoplite/.git/config",
        "shoplite/.GIT/config",
        "other.txt",
    ],
)
def test_everything_else_is_refused(folders: tuple[Path, Path], path: str) -> None:
    project, shoplite = folders
    with pytest.raises(AccessDenied):
        Allowlist(shoplite, project).read_text(project.parent / path)


@pytest.mark.parametrize("root", ["shoplite", "pipeline-medic/runbooks"])
def test_links_cannot_lead_outside(folders: tuple[Path, Path], root: str) -> None:
    project, shoplite = folders
    link = project.parent / root / "link"
    link.symlink_to(project / "docs")
    with pytest.raises(AccessDenied):
        Allowlist(shoplite, project).read_text(link / "chaos-results.md")


def test_relative_paths_are_refused(folders: tuple[Path, Path]) -> None:
    project, shoplite = folders
    with pytest.raises(AccessDenied, match="absolute"):
        Allowlist(shoplite, project).resolve(Path("app.py"))


@pytest.mark.parametrize(
    "wrong", [".", "pipeline-medic", "pipeline-medic/docs", "missing"]
)
def test_wrong_shoplite_folder_is_refused(
    folders: tuple[Path, Path], wrong: str
) -> None:
    project, _ = folders
    with pytest.raises(AccessDenied):
        Allowlist(project.parent / wrong, project)


def test_runbooks_may_not_be_a_link(folders: tuple[Path, Path]) -> None:
    project, shoplite = folders
    (project / "runbooks" / "RB-001.md").unlink()
    (project / "runbooks").rmdir()
    (project / "runbooks").symlink_to(project / "docs")
    with pytest.raises(AccessDenied, match="link"):
        Allowlist(shoplite, project)


def test_the_real_answer_key_is_refused(folders: tuple[Path, Path]) -> None:
    _, shoplite = folders
    allowed = Allowlist(shoplite)
    for name in ("docs/chaos-results.md", "chaos-lab/README.md"):
        with pytest.raises(AccessDenied):
            allowed.resolve(PROJECT_ROOT / name)


def test_only_the_shoplite_repository() -> None:
    assert require_repo(SHOPLITE_REPO) == SHOPLITE_REPO
    for repo in ("biswadip98/pipeline-medic", f"{SHOPLITE_REPO}-fork", ""):
        with pytest.raises(AccessDenied):
            require_repo(repo)
