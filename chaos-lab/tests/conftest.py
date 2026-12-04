import io
import subprocess
import tarfile
from pathlib import Path

import pytest
from chaos.lab import clone_dir


@pytest.fixture(scope="session")
def shoplite_main(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A copy of shoplite's main, read from the local clone (no network)."""
    clone = clone_dir()
    archive = subprocess.run(
        ["git", "-C", str(clone), "archive", "origin/main"],
        check=False,
        capture_output=True,
    )
    if archive.returncode != 0:
        pytest.fail(f"need a shoplite clone at {clone} (or set SHOPLITE_DIR)")
    folder = tmp_path_factory.mktemp("shoplite")
    with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
        tar.extractall(folder, filter="data")
    return folder
