"""Backend tests. The test database and the API client are in tests/helpers/database.py."""

import pytest
from helpers.database import refuse_real_github


@pytest.fixture(autouse=True)
def no_real_github(monkeypatch: pytest.MonkeyPatch) -> None:
    refuse_real_github(monkeypatch)
