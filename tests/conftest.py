from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from read_with_me.app import create_app
from read_with_me.config import Config


@pytest.fixture
def config(tmp_path: Path) -> Config:
    """Default config pointed at a fresh temporary data directory."""
    return Config(data_dir=tmp_path / "data")


@pytest.fixture
def client(config: Config) -> Iterator[TestClient]:
    """The app as the browser sees it, backed by a real temp dir and SQLite file."""
    with TestClient(create_app(config)) as test_client:
        yield test_client
