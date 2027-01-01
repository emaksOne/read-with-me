from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from read_with_me.app import create_app
from read_with_me.config import Config
from tests.clients import mac_client
from tests.fake_provider import FakeProvider


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--live",
        action="store_true",
        help="run tests marked live: they call the real Claude and use subscription quota",
    )


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "live: calls the real Claude; skipped unless --live")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--live"):
        return
    skip = pytest.mark.skip(reason="calls the real Claude; run with --live")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def config(tmp_path: Path) -> Config:
    """Default config pointed at a fresh temporary data directory."""
    return Config(data_dir=tmp_path / "data")


@pytest.fixture
def provider() -> FakeProvider:
    return FakeProvider()


@pytest.fixture
def client(config: Config, provider: FakeProvider) -> Iterator[TestClient]:
    """The app as the browser sees it, backed by a real temp dir and SQLite file,
    with the FakeProvider in place of Claude."""
    with mac_client(create_app(config, provider=provider)) as test_client:
        yield test_client
