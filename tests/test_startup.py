from fastapi.testclient import TestClient

from read_with_me.config import Config


def test_startup_creates_sqlite_database_in_data_dir(
    client: TestClient, config: Config
) -> None:
    databases = list(config.data_dir.glob("*.sqlite3"))

    assert len(databases) == 1
    assert databases[0].read_bytes().startswith(b"SQLite format 3\x00")
